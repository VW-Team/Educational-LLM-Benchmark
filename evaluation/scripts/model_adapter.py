"""Implement this one function when a provider has been selected."""


def call_model(request, config):
    """Return final answer text (str).

    request contains item_id, subject, question_type and messages only.
    messages use text and image_url content blocks; images are embedded data URLs.
    config is config/model.example.json. Read secrets from its api_key_env.
    Do not log secrets. Preserve raw final response as returned text.
    This interface performs no API calls until implemented.
    """
    raise NotImplementedError('模型调用尚未接入，请实现 scripts/model_adapter.py 的 call_model。')
