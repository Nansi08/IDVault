import importlib
import shutil
import requests
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

try:
    load_dotenv = importlib.import_module("dotenv").load_dotenv
except ModuleNotFoundError:  # pragma: no cover - optional dependency safeguard
    def load_dotenv(*_args, **_kwargs):
        logging.warning("python-dotenv not installed; skipping .env loading.")
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    send_from_directory,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename
from web3 import Web3
from web3.exceptions import BadFunctionCallOutput, Web3RPCError

load_dotenv()
logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")

BASE_DIR = Path(__file__).parent.resolve()  
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
VC_DIR = DATA_DIR / "vc"
LOCAL_IPFS_DIR = BASE_DIR / "local_ipfs"

for directory in (DATA_DIR, UPLOAD_DIR, VC_DIR, LOCAL_IPFS_DIR):
    directory.mkdir(parents=True, exist_ok=True)

STUDENT_FILE = DATA_DIR / "students.json"
FACULTY_FILE = DATA_DIR / "faculty.json"
COMPANY_FILE = DATA_DIR / "companies.json"

for data_file in (STUDENT_FILE, FACULTY_FILE, COMPANY_FILE):
    if not data_file.exists():
        data_file.write_text(json.dumps({}, indent=2))

GANACHE_URL = os.getenv("GANACHE_URL", "http://127.0.0.1:8545")
CONTRACT_DATA_FILE = BASE_DIR / "contract_data.json"
CONTRACT_ARTIFACT_FILE = BASE_DIR / "build" / "contracts" / "VeriLock.json"
IPFS_API = os.getenv("IPFS_API", "/ip4/127.0.0.1/tcp/5003/http")
IPFS_GATEWAY = os.getenv("IPFS_GATEWAY", "https://ipfs.io/ipfs/")
COLLEGE_WALLET_ENV = os.getenv("COLLEGE_WALLET")
COLLEGE_NAME = os.getenv("COLLEGE_NAME", "VeriLock College")

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "verilock-dev-secret")


class IPFSLike(Protocol):
    gateway: str

    def upload_file(self, path: Path) -> str: ...

    def upload_json(self, payload: Dict[str, Any]) -> str: ...

    def fetch_json(self, cid: str) -> Dict[str, Any]: ...

    def gateway_url(self, cid: str) -> str: ...


class IPFSService:
    def __init__(self, api_address: str, gateway: str):
        if api_address.startswith("/ip4"):
            parts = api_address.split("/")
            host = parts[2]
            port = parts[4]
            self.api_url = f"http://{host}:{port}"
        else:
            self.api_url = api_address

        self.gateway = gateway.rstrip("/") + "/"

        try:
            r = requests.post(f"{self.api_url}/api/v0/version", timeout=5)
            if r.status_code != 200:
                raise RuntimeError("IPFS API not responding")
        except Exception as e:
            raise RuntimeError("Unable to connect to IPFS. Please ensure daemon is running.") from e

    def upload_file(self, path: Path) -> str:
        url = f"{self.api_url}/api/v0/add"
        with open(path, "rb") as f:
            response = requests.post(url, files={"file": f}, timeout=60)

        if response.status_code != 200:
            raise RuntimeError("IPFS file upload failed: " + response.text)

        return response.json()["Hash"]

    def upload_json(self, payload: Dict[str, Any]) -> str:
        url = f"{self.api_url}/api/v0/add"
        json_bytes = json.dumps(payload).encode("utf-8")

        response = requests.post(
            url, files={"file": ("data.json", json_bytes)}, timeout=60
        )

        if response.status_code != 200:
            raise RuntimeError("IPFS JSON upload failed: " + response.text)

        return response.json()["Hash"]

    def fetch_json(self, cid: str) -> Dict[str, Any]:
        url = f"{self.api_url}/api/v0/cat?arg={cid}"
        response = requests.post(url, timeout=30)

        if response.status_code != 200:
            raise RuntimeError("IPFS fetch failed: " + response.text)

        return json.loads(response.text)

    def gateway_url(self, cid: str) -> str:
        return f"{self.gateway}{cid}"


class LocalIPFSService:
    def __init__(self, storage_dir: Path):
        self.storage_dir = storage_dir
        self.gateway = "/local-ipfs/"

    def upload_file(self, path: Path) -> str:
        cid = f"{uuid.uuid4().hex}_{secure_filename(path.name)}"
        destination = self.storage_dir / cid
        shutil.copy2(path, destination)
        return cid

    def upload_json(self, payload: Dict[str, Any]) -> str:
        cid = f"{uuid.uuid4().hex}.json"
        destination = self.storage_dir / cid
        destination.write_text(json.dumps(payload, indent=2))
        return cid

    def fetch_json(self, cid: str) -> Dict[str, Any]:
        target = self.storage_dir / cid
        if not target.exists():
            raise RuntimeError(f"Local CID {cid} not found.")
        return json.loads(target.read_text())

    def gateway_url(self, cid: str) -> str:
        return f"{self.gateway}{cid}"


class ResilientIPFSService:
    def __init__(self, primary: Optional[IPFSLike], fallback: IPFSLike):
        self._primary = primary
        self._fallback = fallback
        self._active: IPFSLike = primary or fallback

    def _switch_to_fallback(self, reason: str) -> None:
        if self._active is self._fallback:
            raise RuntimeError(reason)
        logging.warning("Primary IPFS failed (%s). Switching to local fallback.", reason)
        self._active = self._fallback

    def upload_file(self, path: Path) -> str:
        try:
            return self._active.upload_file(path)
        except RuntimeError as exc:
            self._switch_to_fallback(str(exc))
            return self._active.upload_file(path)

    def upload_json(self, payload: Dict[str, Any]) -> str:
        try:
            return self._active.upload_json(payload)
        except RuntimeError as exc:
            self._switch_to_fallback(str(exc))
            return self._active.upload_json(payload)

    def fetch_json(self, cid: str) -> Dict[str, Any]:
        try:
            return self._active.fetch_json(cid)
        except RuntimeError as exc:
            self._switch_to_fallback(str(exc))
            return self._active.fetch_json(cid)

    def gateway_url(self, cid: str) -> str:
        return self._active.gateway_url(cid)

    @property
    def gateway(self) -> str:
        return self._active.gateway



def _contract_has_code(w3_instance: Web3, address: str) -> bool:
    try:
        code = w3_instance.eth.get_code(w3_instance.to_checksum_address(address))
        return bool(code and code != b"\x00")
    except Exception:
        return False


def _load_metadata_from_file(w3_instance: Web3) -> Optional[Dict[str, Any]]:
    if not CONTRACT_DATA_FILE.exists():
        return None
    with CONTRACT_DATA_FILE.open() as file:
        metadata = json.load(file)

    address = metadata.get("address")
    abi = metadata.get("abi")
    if not address or not abi:
        return None

    if _contract_has_code(w3_instance, address):
        return {"address": address, "abi": abi}

    logging.warning(
        "contract_data.json points to %s but no bytecode was found on-chain. Attempting artifact resync.",
        address,
    )
    return None


def _load_metadata_from_artifact(w3_instance: Web3) -> Optional[Dict[str, Any]]:
    if not CONTRACT_ARTIFACT_FILE.exists():
        logging.error(
            "Unable to find %s. Run `truffle migrate` to generate deployment artifacts.",
            CONTRACT_ARTIFACT_FILE,
        )
        return None

    with CONTRACT_ARTIFACT_FILE.open() as artifact_file:
        artifact = json.load(artifact_file)

    abi = artifact.get("abi")
    networks = artifact.get("networks") or {}
    if not abi or not networks:
        return None

    def _network_sort_key(network_id: str) -> Any:
        try:
            return int(network_id)
        except ValueError:
            return network_id

    for network_id in sorted(networks.keys(), key=_network_sort_key, reverse=True):
        address = networks[network_id].get("address")
        if not address:
            continue
        if _contract_has_code(w3_instance, address):
            metadata = {"address": address, "abi": abi}
            CONTRACT_DATA_FILE.write_text(json.dumps(metadata, indent=2))
            logging.info(
                "Auto-synced VeriLock contract at %s from artifact network %s.", address, network_id
            )
            return metadata

    return None


def load_contract(w3_instance: Web3):
    metadata = _load_metadata_from_file(w3_instance)
    if not metadata:
        metadata = _load_metadata_from_artifact(w3_instance)
    if not metadata:
        raise RuntimeError(
            "Unable to locate a deployed VeriLock contract. Please run `truffle migrate` first."
        )
    return metadata["address"], metadata["abi"]


w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
if not w3.is_connected():
    raise RuntimeError(f"Cannot connect to Ganache at {GANACHE_URL}")

if not w3.eth.accounts:
    raise RuntimeError("No unlocked accounts found in Ganache.")

contract_address, contract_abi = load_contract(w3)
contract = w3.eth.contract(address=w3.to_checksum_address(contract_address), abi=contract_abi)

college_wallet_default = COLLEGE_WALLET_ENV or (w3.eth.accounts[1] if len(w3.eth.accounts) > 1 else w3.eth.accounts[0])
COLLEGE_WALLET = w3.to_checksum_address(college_wallet_default)

# Verify that COLLEGE_WALLET matches the contract's college address
try:
    contract_college = contract.functions.college().call()
    if contract_college.lower() != COLLEGE_WALLET.lower():
        logging.warning(
            "COLLEGE_WALLET (%s) does not match contract's college address (%s). "
            "This may cause access control issues. Updating contract to use current COLLEGE_WALLET.",
            COLLEGE_WALLET,
            contract_college,
        )
        # Try to update the contract's college address if we're the owner
        try:
            owner = contract.functions.owner().call()
            if owner.lower() in [acc.lower() for acc in w3.eth.accounts]:
                tx_hash = contract.functions.setCollege(COLLEGE_WALLET).transact({"from": owner})
                w3.eth.wait_for_transaction_receipt(tx_hash)
                logging.info("Updated contract college address to %s", COLLEGE_WALLET)
        except Exception as update_exc:
            logging.error("Failed to update contract college address: %s", update_exc)
except Exception as check_exc:
    logging.warning("Could not verify college wallet match: %s", check_exc)
fallback_ipfs = LocalIPFSService(LOCAL_IPFS_DIR)
primary_ipfs: Optional[IPFSService] = None
try:
    primary_ipfs = IPFSService(IPFS_API, IPFS_GATEWAY)
    logging.info("Connected to remote IPFS node at %s", IPFS_API)
except RuntimeError as exc:
    logging.warning(
        "IPFS unavailable (%s). Using local storage at %s.",
        exc,
        LOCAL_IPFS_DIR,
    )

ipfs_service = ResilientIPFSService(primary_ipfs, fallback_ipfs)


def compute_sha256(file_stream) -> str:
    file_stream.seek(0)
    sha = hashlib.sha256()
    for chunk in iter(lambda: file_stream.read(4096), b""):
        sha.update(chunk)
    file_stream.seek(0)
    return sha.hexdigest()


def load_users(role: str) -> Dict[str, Any]:
    file_map = {"student": STUDENT_FILE, "faculty": FACULTY_FILE, "company": COMPANY_FILE}
    with file_map[role].open() as file:
        return json.load(file)


def save_users(role: str, users: Dict[str, Any]) -> None:
    file_map = {"student": STUDENT_FILE, "faculty": FACULTY_FILE, "company": COMPANY_FILE}
    file_map[role].write_text(json.dumps(users, indent=2))


def find_user_by_wallet(role: str, wallet: str) -> Optional[Dict[str, Any]]:
    wallet_checksum = w3.to_checksum_address(wallet)
    users = load_users(role)
    for _, data in users.items():
        stored_wallet = data.get("wallet")
        if stored_wallet and w3.to_checksum_address(stored_wallet) == wallet_checksum:
            return data
    return None


def wallet_from_session() -> str:
    wallet = session.get("wallet")
    if not wallet:
        abort(401)
    return w3.to_checksum_address(wallet)


def require_role(role: str):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if session.get("role") != role:
                flash(f"Please log in as {role} to continue.", "warning")
                return redirect(url_for("login", role=role))
            return func(*args, **kwargs)

        return wrapper

    return decorator


def require_api_role(role: str):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if session.get("role") != role:
                return jsonify({"error": "Unauthorized"}), 403
            return func(*args, **kwargs)

        return wrapper

    return decorator


def serialize_document(raw_doc: List[Any], doc_id: int) -> Dict[str, Any]:
    return {
        "docId": doc_id,
        "docName": raw_doc[0],
        "docHash": raw_doc[1],
        "ipfsCid": raw_doc[2],
        "isVerified": raw_doc[3],
        "canAccess": raw_doc[4],
        "vcCid": raw_doc[5],
        "uploadedAt": raw_doc[6],
        "uploadedAtIso": datetime.fromtimestamp(raw_doc[6], tz=timezone.utc).isoformat(),
        "owner": raw_doc[7],
        "vcAvailable": bool(raw_doc[5]),
        "ipfsGatewayUrl": ipfs_service.gateway_url(raw_doc[2]) if raw_doc[2] else None,
    }


def _resolve_call_from(student_wallet: str, caller: Optional[str] = None) -> Dict[str, str]:
    if caller:
        return {"from": w3.to_checksum_address(caller)}

    student_checksum = w3.to_checksum_address(student_wallet)
    if student_checksum in w3.eth.accounts:
        return {"from": student_checksum}

    logging.info(
        "Student wallet %s not unlocked on node; using college wallet for read-only call.",
        student_wallet,
    )
    return {"from": COLLEGE_WALLET}


def fetch_documents(
    student_wallet: str,
    caller: Optional[str] = None,
    verified_only: bool = False,
) -> List[Dict[str, Any]]:
    """
    Fetch documents for a student with defensive handling for common on-chain issues.

    This function is used by multiple APIs – we centralize the error handling here so
    that a bad/missing contract deployment does not surface as a raw 500 traceback.
    """
    checksum_student = w3.to_checksum_address(student_wallet)
    call_from = _resolve_call_from(student_wallet, caller)

    try:
        if verified_only:
            docs = contract.functions.getVerifiedDocuments(checksum_student).call(call_from)
            return [serialize_document(doc, -1) for doc in docs]

        docs = contract.functions.getDocumentsByStudent(checksum_student).call(call_from)
        return [serialize_document(doc, idx) for idx, doc in enumerate(docs)]
    except (BadFunctionCallOutput, Web3RPCError) as exc:
        # BadFunctionCallOutput: contract/ABI/address mismatch.
        # Web3RPCError (revert): typically access control failure or other require().
        error_msg = str(exc)
        is_access_error = "not authorized" in error_msg.lower() or "revert" in error_msg.lower()
        
        if is_access_error:
            logging.error(
                "Access denied for student %s. Caller: %s, Student: %s. "
                "Contract college: %s, COLLEGE_WALLET: %s",
                checksum_student,
                call_from.get("from"),
                checksum_student,
                contract.functions.college().call() if hasattr(contract, 'functions') else "unknown",
                COLLEGE_WALLET,
            )
        else:
            logging.error(
                "Blockchain read failed for student %s: %s. "
                "Check that contract %s is deployed on %s.",
                checksum_student,
                exc,
                contract_address,
                GANACHE_URL,
            )
        raise RuntimeError(
            "Unable to read documents from the blockchain. Please try again later."
        ) from exc


def ensure_company_authorized(wallet: str) -> None:
    try:
        is_authorized = contract.functions.authorizedCompanies(wallet).call()
        if not is_authorized:
            tx_hash = contract.functions.updateCompanyAuthorization(wallet, True).transact({"from": COLLEGE_WALLET})
            w3.eth.wait_for_transaction_receipt(tx_hash)
    except ValueError as exc:
        logging.error("Failed to authorize company wallet %s: %s", wallet, exc)


class VCWorker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        # The actual filter is created lazily in the run loop so that if Ganache
        # is restarted (which clears filters) we can recreate it on the fly.
        self.filter = None


    def run(self):
        logging.info("VC worker listening for DocumentVerified events…")
        while True:
            try:
                if self.filter is None:
                    self.filter = contract.events.DocumentVerified.create_filter(from_block="latest")

                for event in self.filter.get_new_entries():
                    self.handle_event(event)
            except Exception as exc:  # pragma: no cover - background loop
                logging.error("VC worker error: %s", exc)
                # If Ganache was restarted, filters become invalid; force recreation.
                self.filter = None
                time.sleep(5)
            time.sleep(4)

    def handle_event(self, event):
        args = event["args"]
        student = args["student"]
        doc_id = args["documentId"]
        logging.info("Generating VC for student %s document %s", student, doc_id)
        document = contract.functions.getDocument(student, doc_id).call({"from": COLLEGE_WALLET})
        payload = self._build_vc_payload(student, doc_id, document)
        local_path = VC_DIR / f"{payload['vcUuid']}.json"
        local_path.write_text(json.dumps(payload, indent=2))
        cid = ipfs_service.upload_file(local_path)
        tx_hash = contract.functions.storeVCCid(student, doc_id, cid).transact({"from": COLLEGE_WALLET})
        w3.eth.wait_for_transaction_receipt(tx_hash)
        logging.info("VC stored on IPFS (%s) and referenced on-chain.", cid)

    def _build_vc_payload(self, student: str, doc_id: int, doc_raw: List[Any]) -> Dict[str, Any]:
        student_profile = find_user_by_wallet("student", student) or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        vc_uuid = str(uuid.uuid4())
        return {
            "vcUuid": vc_uuid,
            "student": {
                "address": student,
                "name": student_profile.get("name"),
                "username": student_profile.get("username"),
            },
            "document": {
                "idOnChain": doc_id,
                "name": doc_raw[0],
                "hash": doc_raw[1],
                "ipfsCid": doc_raw[2],
            },
            "issuer": {"name": COLLEGE_NAME, "address": COLLEGE_WALLET},
            "verifiedAt": now_iso,
            "vcVersion": "1.0",
        }


vc_worker = VCWorker()
vc_worker.start()


@app.context_processor
def inject_globals():
    return {
        "session_role": session.get("role"),
        "session_name": session.get("name"),
        "session_wallet": session.get("wallet"),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/features")
def features():
    return render_template("features.html")


@app.route("/upload")
def legacy_upload_redirect():
    flash("Document upload now lives inside the Student Dashboard.", "info")
    return redirect(url_for("student_dashboard"))


@app.route("/verify")
def legacy_verify_redirect():
    flash("Verification now happens via the College Dashboard.", "info")
    return redirect(url_for("faculty_dashboard"))


@app.route("/student/dashboard")
@require_role("student")
def student_dashboard():
    return render_template("student_dashboard.html", ipfs_gateway=ipfs_service.gateway)


@app.route("/faculty/dashboard")
@require_role("faculty")
def faculty_dashboard():
    return render_template("faculty_dashboard.html")


@app.route("/company/dashboard")
@require_role("company")
def company_dashboard():
    return render_template("company_dashboard.html")


@app.route("/login/<role>", methods=["GET", "POST"])
def login(role):
    if request.method == "POST":
        email = request.form.get("email", "").lower()
        password = request.form.get("password")
        users = load_users(role)
        user = users.get(email)

        if not user or user.get("password") != password:
            flash("Invalid credentials. Try again.", "danger")
            return redirect(url_for("login", role=role))

        wallet = user.get("wallet")
        if not wallet:
            flash("Wallet address missing for this account. Please contact support.", "danger")
            return redirect(url_for("login", role=role))

        wallet_checksum = w3.to_checksum_address(wallet)
        # If this wallet is not one of Ganache's unlocked accounts, transparently
        # fall back to the first available account so that transactions do not
        # fail with \"sender account not recognized\" during local development.
        if wallet_checksum not in w3.eth.accounts:
            logging.warning(
                "Wallet %s not an unlocked Ganache account; using %s for on-chain operations.",
                wallet_checksum,
                w3.eth.accounts[0],
            )
            wallet_checksum = w3.to_checksum_address(w3.eth.accounts[0])
        session["user"] = email
        session["role"] = role
        session["wallet"] = wallet_checksum
        session["name"] = user.get("name")
        session["username"] = user.get("username")

        if role == "company":
            ensure_company_authorized(wallet_checksum)

        flash("Login successful!", "success")

        destination = {
            "student": "student_dashboard",
            "faculty": "faculty_dashboard",
            "company": "company_dashboard",
        }.get(role, "index")
        return redirect(url_for(destination))

    return render_template(f"login_{role}.html")


@app.route("/signup/<role>", methods=["GET", "POST"])
def signup(role):
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").lower()
        password = request.form.get("password")
        wallet_address = request.form.get("wallet_address")
        username = request.form.get("username", "").strip() or None
        organization = request.form.get("organization", "").strip() or None

        if not all([name, email, password, wallet_address]):
            flash("All fields are required.", "danger")
            return redirect(url_for("signup", role=role))

        try:
            wallet_checksum = w3.to_checksum_address(wallet_address)
        except ValueError:
            flash("Invalid wallet address.", "danger")
            return redirect(url_for("signup", role=role))

        users = load_users(role)
        if email in users:
            flash("Account already exists. Please log in.", "warning")
            return redirect(url_for("login", role=role))

        payload = {
            "name": name,
            "password": password,
            "wallet": wallet_checksum,
        }

        if role == "student":
            payload["username"] = username or email.split("@")[0]
        if role == "company":
            payload["organization"] = organization or name
        if role == "faculty":
            payload["designation"] = organization

        users[email] = payload
        save_users(role, users)

        if role == "company":
            ensure_company_authorized(wallet_checksum)

        flash("Account created successfully! Please log in.", "success")
        return redirect(url_for("login", role=role))

    return render_template(f"signup_{role}.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.get("/api/student/documents")
@require_api_role("student")
def api_student_documents():
    wallet = wallet_from_session()
    try:
        docs = fetch_documents(wallet)
        return jsonify({"documents": docs})
    except Exception as exc:
        # For the student dashboard we prefer to degrade gracefully – if the
        # blockchain call fails (e.g. due to access control or deployment
        # issues), log it and return an empty list so the page still loads.
        logging.warning("Student documents fetch failed; returning empty list: %s", exc)
        return jsonify({"documents": []})


@app.post("/api/student/documents")
@require_api_role("student")
def api_upload_document():
    wallet = wallet_from_session()
    doc_name = request.form.get("doc_name", "").strip()
    uploaded_file = request.files.get("file")

    if not doc_name or not uploaded_file:
        return jsonify({"error": "Document name and file are required."}), 400

    filename = secure_filename(uploaded_file.filename)
    student_dir = UPLOAD_DIR / wallet
    student_dir.mkdir(parents=True, exist_ok=True)
    file_path = student_dir / filename
    uploaded_file.save(file_path)

    with open(file_path, "rb") as data:
        doc_hash = compute_sha256(data)

    try:
        ipfs_cid = ipfs_service.upload_file(file_path)
        tx_hash = (
            contract.functions.uploadDocument(doc_name, doc_hash, ipfs_cid)
            .transact({"from": wallet})
        )
        w3.eth.wait_for_transaction_receipt(tx_hash)
    except ValueError as exc:
        logging.error("Upload failed: %s", exc)
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # pragma: no cover - defensive guard for runtime issues
        logging.exception("Unexpected upload failure")
        return jsonify({"error": "Upload failed due to server error."}), 500

    docs = fetch_documents(wallet)
    return jsonify({"message": "Document uploaded", "documents": docs})


@app.post("/api/student/documents/<int:doc_id>/access")
@require_api_role("student")
def api_update_access(doc_id: int):
    wallet = wallet_from_session()
    allow = request.json.get("allow")
    if allow is None:
        return jsonify({"error": "allow flag required"}), 400

    try:
        if allow:
            tx_hash = contract.functions.giveAccess(doc_id).transact({"from": wallet})
        else:
            tx_hash = contract.functions.revokeAccess(doc_id).transact({"from": wallet})
        w3.eth.wait_for_transaction_receipt(tx_hash)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    docs = fetch_documents(wallet)
    return jsonify({"documents": docs})


@app.get("/api/student/documents/<int:doc_id>/vc")
@require_api_role("student")
def api_fetch_vc(doc_id: int):
    wallet = wallet_from_session()
    document = contract.functions.getDocument(wallet, doc_id).call({"from": wallet})
    serialized = serialize_document(document, doc_id)
    vc_cid = serialized.get("vcCid")
    if not vc_cid:
        return jsonify({"error": "VC not available"}), 404

    vc_payload = ipfs_service.fetch_json(vc_cid)
    return jsonify(
        {
            "vcCid": vc_cid,
            "vc": vc_payload,
            "gatewayUrl": ipfs_service.gateway_url(vc_cid),
        }
    )


@app.get("/api/college/documents")
@require_api_role("faculty")
def api_college_documents():
    students = load_users("student")
    pending: List[Dict[str, Any]] = []
    errors = []
    
    for email, data in students.items():
        wallet = data.get("wallet")
        if not wallet:
            continue
        try:
            docs = fetch_documents(wallet, caller=COLLEGE_WALLET)
            for doc in docs:
                if doc["canAccess"] and not doc["isVerified"]:
                    doc["studentAddress"] = wallet
                    doc["studentName"] = data.get("name") or email
                    pending.append(doc)
        except RuntimeError as exc:
            error_msg = str(exc)
            errors.append(f"Student {email} ({wallet}): {error_msg}")
            logging.error("Skipping student %s due to blockchain error: %s", email, exc)
            continue
    
    if errors and not pending:
        # If we have errors and no documents, log a summary
        logging.warning(
            "College documents fetch completed with %d errors and %d pending documents. "
            "Errors: %s",
            len(errors),
            len(pending),
            "; ".join(errors[:3]),  # Show first 3 errors
        )
    
    return jsonify({"documents": pending})


@app.post("/api/college/verify")
@require_api_role("faculty")
def api_college_verify():
    payload = request.get_json() or {}
    student_wallet = payload.get("studentWallet")
    doc_id = payload.get("docId")

    if not student_wallet or doc_id is None:
        return jsonify({"error": "studentWallet and docId are required"}), 400

    try:
        checksum_student = w3.to_checksum_address(student_wallet)
        tx_hash = contract.functions.verifyDocument(checksum_student, doc_id).transact(
            {"from": COLLEGE_WALLET}
        )
        w3.eth.wait_for_transaction_receipt(tx_hash)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"message": "Document verified. VC will be generated shortly."})


@app.get("/api/company/documents")
@require_api_role("company")
def api_company_documents():
    query = request.args.get("query", "").strip().lower()
    if not query:
        return jsonify({"error": "Query is required"}), 400

    students = load_users("student")
    target_wallet = None

    if query.startswith("0x"):
        try:
            target_wallet = w3.to_checksum_address(query)
        except ValueError:
            return jsonify({"error": "Invalid wallet address"}), 400
    else:
        for data in students.values():
            username = data.get("username", "").lower()
            if username == query:
                target_wallet = w3.to_checksum_address(data["wallet"])
                break

    if not target_wallet:
        return jsonify({"error": "Student not found"}), 404

    company_wallet = wallet_from_session()
    try:
        docs = fetch_documents(target_wallet, caller=company_wallet, verified_only=True)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500

    for doc in docs:
        vc_cid = doc.get("vcCid")
        if vc_cid:
            try:
                doc["vcGatewayUrl"] = ipfs_service.gateway_url(vc_cid)
                doc["vc"] = ipfs_service.fetch_json(vc_cid)
            except Exception as exc:
                logging.error("Unable to fetch VC %s: %s", vc_cid, exc)

    return jsonify({"documents": docs, "studentWallet": target_wallet})


@app.route("/local-ipfs/<path:cid>")
def serve_local_ipfs(cid: str):
    safe_cid = secure_filename(cid)
    if safe_cid != cid:
        abort(404)
    target = LOCAL_IPFS_DIR / safe_cid
    if not target.exists():
        abort(404)
    return send_from_directory(LOCAL_IPFS_DIR, safe_cid)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5002, debug=True)
