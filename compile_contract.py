from solcx import compile_standard, install_solc
import json
from pathlib import Path

ROOT = Path(__file__).parent.resolve()
CONTRACT_FILENAME = "VeriLock.sol"
CONTRACT_PATH = ROOT / "contracts" / CONTRACT_FILENAME
OUTPUT_PATH = ROOT / "compiled.json"
SOLIDITY_VERSION = "0.8.20"

install_solc(SOLIDITY_VERSION)

with CONTRACT_PATH.open("r") as file:
    contract_source = file.read()

compiled_sol = compile_standard(
    {
        "language": "Solidity",
        "sources": {CONTRACT_FILENAME: {"content": contract_source}},
        "settings": {
            "outputSelection": {"*": {"*": ["abi", "metadata", "evm.bytecode", "evm.sourceMap"]}}
        },
    },
    solc_version=SOLIDITY_VERSION,
)

with OUTPUT_PATH.open("w") as f:
    json.dump(compiled_sol, f, indent=2)

print(f"✅ Contract compiled successfully! Output saved to {OUTPUT_PATH}")
