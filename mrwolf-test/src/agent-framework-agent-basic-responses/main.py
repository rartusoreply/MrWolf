# Copyright (c) Microsoft. All rights reserved.
from agent_framework_foundry_hosting import ResponsesHostServer
from dotenv import load_dotenv

from hitl_adapter import install_text_reply_adapter
from workflow_builder import build_workflow

load_dotenv()


def main():
    patched = install_text_reply_adapter()
    print(f"Adattatore risposte testuali installato su WorkflowAgent.{patched}")
    workflow = build_workflow()
    # ResponsesHostServer accetta un agent: esponiamo il workflow come agente.
    agent = workflow.as_agent(name="MrWolfv2")
    server = ResponsesHostServer(agent)
    server.run()


if __name__ == "__main__":
    main()
