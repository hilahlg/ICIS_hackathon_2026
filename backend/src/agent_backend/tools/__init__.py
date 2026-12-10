"""Tools the agent can call. One module per tool (or group of related tools).

A tool is a plain function with type hints and a docstring: the docstring and the parameter
types are what the model sees, so write them for the model. Register it in `agent.py`
(`tools=[...]`). See `example.py`.
"""
