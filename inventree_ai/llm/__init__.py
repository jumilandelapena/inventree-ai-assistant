"""The model layer of the plugin.

Nothing in this package imports Django or InvenTree, so it can be tested with
plain pytest and no database.

- ``gateway``  one entry point, :func:`gateway.run`, and the two backends
- ``tasks``    every model task: its frozen system prompt and output schema
- ``schemas``  the Pydantic output models
- ``mock``     deterministic answers used when no API key is configured
- ``pricing``  token prices and cost
- ``guard``    wrapping of untrusted text
"""
