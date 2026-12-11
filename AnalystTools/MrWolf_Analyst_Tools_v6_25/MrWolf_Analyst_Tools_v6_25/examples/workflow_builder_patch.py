"""Minimal integration pattern: keep every workflow edge and handoff unchanged."""

import os

from agent_framework import Agent
from agent_framework.foundry import FoundryChatClient
from azure.identity import DefaultAzureCredential

from mrwolf_analyst_tools import AnalystToolRuntime

# Create one runtime for the process. Credentials/URLs are read from the environment.
analyst_tool_runtime = AnalystToolRuntime.from_env()

client = FoundryChatClient(
    project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
    model=os.environ["AZURE_AI_MODEL_DEPLOYMENT_NAME"],
    credential=DefaultAzureCredential(),
)

# Replace only the existing Analyst construction. Keep the existing v6.25 instructions,
# existing tools, executor names, WorkflowBuilder edges and handoffs as they are.
existing_analyst_tools = []  # copy the current list here, if present
analyst = Agent(
    client=client,
    name="Analyst",
    instructions=os.environ["ANALYST_INSTRUCTIONS_V6_25"],
    tools=analyst_tool_runtime.analyst_tools(existing_analyst_tools),
)

# Existing code continues unchanged, for example:
# workflow = (
#     WorkflowBuilder(...)
#     ... existing executors, edges and handoffs ...
#     .build()
# )
#
# Do not attach these tools to MrWolfv2, DocumentWriter, TestEngineer or TechWriter.
