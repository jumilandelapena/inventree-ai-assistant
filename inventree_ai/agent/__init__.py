"""The chat assistant (feature 26).

- :mod:`.tools` holds what the assistant can do: look things up with the
  rights of the person it talks to, and prepare suggestions for that person
  to approve. No tool changes a record.
- :mod:`.planner` and :mod:`.scripted` answer without a model, from rules.
  They are the mock backend of the chat.
- :mod:`.runner` runs one turn of a conversation on the Claude API or on the
  rules, and records what was looked up and what it cost.
"""
