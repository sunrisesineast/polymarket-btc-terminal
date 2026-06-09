from __future__ import annotations

from py_clob_client_v2 import ApiCreds, AssetType, BalanceAllowanceParams, ClobClient, SignatureTypeV2

from server.config import Settings


def build_l1_client(settings: Settings) -> ClobClient:
    settings.require_onboard()
    return ClobClient(
        host=settings.clob_host,
        chain_id=settings.chain_id,
        key=settings.private_key,
    )


def build_trading_client(settings: Settings) -> ClobClient:
    settings.require_trading()
    creds = ApiCreds(
        api_key=settings.clob_api_key,
        api_secret=settings.clob_secret,
        api_passphrase=settings.clob_passphrase,
    )
    return ClobClient(
        host=settings.clob_host,
        chain_id=settings.chain_id,
        key=settings.private_key,
        creds=creds,
        signature_type=SignatureTypeV2.POLY_1271,
        funder=settings.deposit_wallet,
    )


def derive_and_save_credentials(settings: Settings) -> ApiCreds:
    client = build_l1_client(settings)
    creds = client.create_or_derive_api_key()
    return creds


def sync_balances(client: ClobClient, token_id: str | None = None) -> None:
    client.update_balance_allowance(
        BalanceAllowanceParams(
            asset_type=AssetType.COLLATERAL,
            signature_type=SignatureTypeV2.POLY_1271,
        )
    )
    if token_id:
        client.update_balance_allowance(
            BalanceAllowanceParams(
                asset_type=AssetType.CONDITIONAL,
                token_id=token_id,
                signature_type=SignatureTypeV2.POLY_1271,
            )
        )


def get_collateral_balance(client: ClobClient) -> float:
    try:
        resp = client.get_balance_allowance(
            BalanceAllowanceParams(
                asset_type=AssetType.COLLATERAL,
                signature_type=SignatureTypeV2.POLY_1271,
            )
        )
        balance = float(resp.get("balance", 0)) / 1_000_000
        return balance
    except Exception:
        return 0.0
