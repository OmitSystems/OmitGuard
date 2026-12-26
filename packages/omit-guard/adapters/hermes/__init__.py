import threading

from omit_guard import api

from . import cli, gate, tools


def register(ctx):
    threading.Thread(target=api.warm_names, daemon=True).start()
    ctx.register_hook("transform_tool_result", gate.transform_tool_result)
    ctx.register_hook("transform_llm_output", gate.transform_llm_output)
    for name, schema in tools.SCHEMAS.items():
        ctx.register_tool(name=name, toolset="omit-guard", schema=schema, handler=tools.HANDLERS[name],
                          description=schema["description"])
    ctx.register_cli_command(name="omit", help="Omit Agent Guard", setup_fn=cli.setup, handler_fn=cli.handle)
