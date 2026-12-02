"""Version-safe lookups shared by probes and tests.

AstrBot moves internal modules between minor releases; the plugin's supported
range still spans those moves. Keep the fallbacks here instead of repeating
them, and never import a moved module at plugin import time.
"""


def function_tool_executor():
    """Return the SDK function-tool executor for the installed AstrBot.

    AstrBot 4.30 moved ``FunctionToolExecutor`` from
    ``astrbot.core.astr_agent_tool_exec`` to
    ``astrbot.core.astr_agent_runtime.tool_executor``.
    """
    try:
        from astrbot.core.astr_agent_runtime.tool_executor import FunctionToolExecutor
    except ImportError:
        from astrbot.core.astr_agent_tool_exec import FunctionToolExecutor
    return FunctionToolExecutor
