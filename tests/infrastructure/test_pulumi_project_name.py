"""The main stack's Pulumi project name is one constant, and it stays "llmaven".

The state backend keys stacks by project, so renaming it hides every live
stack and the next deploy builds fresh infrastructure (#187). deploy, destroy,
refresh, cancel and status used to repeat the literal; changing only some of
them would leave status or cancel reporting "no stack" during an incident.
"""

from __future__ import annotations

import ast
from pathlib import Path

from llmaven.deployment import deploy


def test_pulumi_project_name_is_still_llmaven():
    assert deploy.PULUMI_PROJECT_NAME == "llmaven"


def test_deploy_module_has_no_other_hardcoded_project_name():
    tree = ast.parse(Path(deploy.__file__).read_text())
    literals = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and node.value == "llmaven"
    ]
    # Only the constant's own assignment may spell it out.
    assert len(literals) == 1, f'"llmaven" literals at lines {literals}'
