"""List mini models available to the configured OpenAI account."""
from engine import get_openai_client


if __name__ == "__main__":
    model_ids = sorted(
        model.id for model in get_openai_client().models.list().data
        if "mini" in model.id.casefold()
    )
    print("\n".join(model_ids))
