import os

from flow44.sandbox.pnpm_mixin import render_vite_config


def restamp_vite_config(workspace_dir: str, template_dir: str, project_id: str) -> str:
    if not os.path.isfile(os.path.join(workspace_dir, "package.json")):
        return "workspace not present on this pod or not scaffolded, skipped"

    dest_path = os.path.join(workspace_dir, "vite.config.ts")
    content = render_vite_config(template_dir, project_id)
    if os.path.isfile(dest_path):
        with open(dest_path, encoding="utf-8") as f:
            if f.read() == content:
                return "already up to date"

    with open(dest_path, "w", encoding="utf-8") as f:
        f.write(content)
    return "restamped"
