"""
Utility script that syncs the latest Truffle deployment with the Flask backend.

Usage:
    python deploy_contract.py --network 5777
"""

import argparse
import json
from pathlib import Path

DEFAULT_NETWORK_ID = "5777"
ROOT = Path(__file__).parent.resolve()
ARTIFACT_PATH = ROOT / "build" / "contracts" / "VeriLock.json"
OUTPUT_PATH = ROOT / "contract_data.json"


def load_artifact() -> dict:
    if not ARTIFACT_PATH.exists():
        raise FileNotFoundError(
            f"{ARTIFACT_PATH} not found. Run `truffle migrate --network development` first."
        )
    with ARTIFACT_PATH.open() as artifact_file:
        return json.load(artifact_file)


def extract_network_data(artifact: dict, network_id: str):
    networks = artifact.get("networks") or {}
    network = networks.get(network_id)
    if not network:
        raise ValueError(
            f"No deployment found for network id {network_id}. "
            "Make sure you ran `truffle migrate --network development`."
        )
    address = network.get("address")
    if not address:
        raise ValueError(f"Network {network_id} is missing a deployed address.")
    return address


def main(network_id: str):
    artifact = load_artifact()
    address = extract_network_data(artifact, network_id)
    abi = artifact.get("abi")
    if not abi:
        raise ValueError("Contract ABI is missing in the artifact.")

    payload = {"address": address, "abi": abi}
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2))
    print(f"✅ Synced VeriLock contract for network {network_id}")
    print(f"📄 ABI + address saved to {OUTPUT_PATH}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync deployed VeriLock contract data.")
    parser.add_argument(
        "--network",
        default=DEFAULT_NETWORK_ID,
        help="Network id from the Truffle artifact (default: 5777 for Ganache)",
    )
    args = parser.parse_args()
    main(args.network)
