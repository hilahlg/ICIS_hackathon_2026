"""The PydanticAI agent. Model-agnostic: the model is passed per run (see api.py)."""

from pydantic_ai import Agent

from agent_backend.tools.example import get_current_time, roll_dice

agent = Agent(
    name="assistant",
    instructions=(
        "You are a friendly, concise assistant. "
        "Use the available tools when they help answer the question."
    ),
    # Add your tools here (see tools/__init__.py).
    tools=[get_current_time, roll_dice],
    # The model is chosen per run from settings / the user's choice, so it can be swapped.
    defer_model_check=True,
)
