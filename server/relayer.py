from __future__ import annotations

import time

from py_builder_relayer_client.client import RelayClient
from py_builder_relayer_client.models import DepositWalletCall, TransactionType
from py_builder_signing_sdk.config import BuilderApiKeyCreds, BuilderConfig
from web3 import Web3

from server.config import CTF_ADDRESS, CTF_EXCHANGE, PUSD_ADDRESS, Settings
MAX_UINT256 = 2**256 - 1


def build_relayer(settings: Settings) -> RelayClient:
    settings.require_onboard()
    builder_config = BuilderConfig(
        local_builder_creds=BuilderApiKeyCreds(
            key=settings.builder_api_key,
            secret=settings.builder_secret,
            passphrase=settings.builder_passphrase,
        )
    )
    return RelayClient(
        settings.relayer_url,
        settings.chain_id,
        settings.private_key,
        builder_config,
    )


def get_deposit_wallet_address(relayer: RelayClient) -> str:
    return relayer.get_expected_deposit_wallet()


def deploy_deposit_wallet_if_needed(relayer: RelayClient) -> str:
    address = get_deposit_wallet_address(relayer)
    print(f"Expected deposit wallet: {address}")
    try:
        response = relayer.deploy_deposit_wallet()
        confirmed = response.wait()
        print(f"Deploy result: {confirmed}")
    except Exception as exc:
        print(f"Deploy skipped or already exists: {exc}")
    return address


def _encode_erc20_approve(spender: str) -> str:
    w3 = Web3()
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(PUSD_ADDRESS),
        abi=[
            {
                "name": "approve",
                "type": "function",
                "inputs": [
                    {"name": "spender", "type": "address"},
                    {"name": "amount", "type": "uint256"},
                ],
                "outputs": [{"type": "bool"}],
            }
        ],
    )
    return contract.encode_abi("approve", [Web3.to_checksum_address(spender), MAX_UINT256])


def _encode_erc1155_set_approval_for_all(operator: str, approved: bool = True) -> str:
    w3 = Web3()
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(CTF_ADDRESS),
        abi=[
            {
                "name": "setApprovalForAll",
                "type": "function",
                "inputs": [
                    {"name": "operator", "type": "address"},
                    {"name": "approved", "type": "bool"},
                ],
                "outputs": [],
            }
        ],
    )
    return contract.encode_abi(
        "setApprovalForAll",
        [Web3.to_checksum_address(operator), approved],
    )


def submit_trading_approvals(relayer: RelayClient, deposit_wallet: str) -> None:
    """Gasless approvals from the deposit wallet via relayer WALLET batch."""
    nonce_payload = relayer.get_nonce(
        relayer.signer.address(),
        TransactionType.WALLET.value,
    )
    wallet_nonce = str(nonce_payload["nonce"])
    deadline = str(int(time.time()) + 600)

    calls = [
        DepositWalletCall(
            target=PUSD_ADDRESS,
            value="0",
            data=_encode_erc20_approve(CTF_EXCHANGE),
        ),
        DepositWalletCall(
            target=CTF_ADDRESS,
            value="0",
            data=_encode_erc1155_set_approval_for_all(CTF_EXCHANGE, True),
        ),
    ]

    print("Submitting gasless approval batch...")
    response = relayer.execute_deposit_wallet_batch(
        calls=calls,
        wallet_address=deposit_wallet,
        nonce=wallet_nonce,
        deadline=deadline,
    )
    confirmed = response.wait()
    print(f"Approvals confirmed: {confirmed}")
