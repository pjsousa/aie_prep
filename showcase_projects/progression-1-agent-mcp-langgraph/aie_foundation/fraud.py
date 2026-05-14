from typing import Any, Dict, List

CLAIM_ERR_DUPLICATE = "DUPLICATE_CLAIM"
CLAIM_ERR_AMOUNT = "AMOUNT_EXCEEDS_THRESHOLD"
CLAIM_ERR_PROVIDER_VELOCITY = "PROVIDER_VELOCITY_HIGH"


def check_duplicate_claim(claim: Dict[str, Any], store_claims: Dict[str, Dict[str, Any]]) -> List[str]:
    flags = []
    claim_id = claim.get("claim_id")
    if claim_id and claim_id in store_claims:
        flags.append(CLAIM_ERR_DUPLICATE)
    return flags


def check_amount_threshold(claim: Dict[str, Any]) -> List[str]:
    flags = []
    amount_cents = claim.get("amount_cents", 0)
    if amount_cents > 10_000_00:
        flags.append(CLAIM_ERR_AMOUNT)
    return flags


def check_provider_velocity(timestamps: List[int], current_timestamp: int) -> List[str]:
    recent_count = sum(1 for t in timestamps if current_timestamp - 60 < t <= current_timestamp)
    if recent_count > 3:
        return [CLAIM_ERR_PROVIDER_VELOCITY]
    return []


def run_fraud_checks(claim: Dict[str, Any], state: Dict[str, Any]) -> List[str]:
    all_flags = []

    all_flags.extend(check_duplicate_claim(claim, state.get("claim_store", {})))

    all_flags.extend(check_amount_threshold(claim))

    provider_id = claim.get("provider_id")
    provider_velocity = state.get("provider_velocity", {})
    current_counter = state.get("current_counter", 0)

    if provider_id:
        timestamps = provider_velocity.get(provider_id, [])
        all_flags.extend(check_provider_velocity(timestamps, current_counter))

    return list(set(all_flags))
