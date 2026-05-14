import json

import agent
import prompts


def classify_claim(claim: dict) -> dict:

    result_text = agent.run_agent(
        system_prompt=prompts.TEMPLATE_CLASSIFIER_SYSTEM, prompt=json.dumps(claim, default=str)
    )

    # check result_text is usable or not

    if result_text is None:
        result = {"classification": "denial", "confidence": 0.0, "rationale": "Could not reason about claim"}
    else:
        try:
            result = json.loads(result_text)
        except json.JSONDecodeError:
            result = {
                "classification": "denial",
                "confidence": 0.0,
                "rationale": f"Failed to parse agent result: {result_text}",
            }

    return result
