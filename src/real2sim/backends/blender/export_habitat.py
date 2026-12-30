"""Export the evaluated static room to self-contained, metric, Y-up glTF."""

import sys
from pathlib import Path

import bpy


def main():
    output = Path(sys.argv[sys.argv.index("--") + 1])
    scene = bpy.context.scene
    if abs(scene.unit_settings.scale_length - 1.0) > 1e-6:
        raise ValueError("Habitat export requires 1 Blender unit = 1 metre")
    result = bpy.ops.export_scene.gltf(
        filepath=str(output),
        export_format="GLB",
        export_yup=True,
        use_renderable=True,
        use_visible=False,
        export_apply=True,
        export_animations=False,
        export_cameras=False,
        export_lights=False,
    )
    if result != {"FINISHED"} or not output.is_file():
        raise RuntimeError("Blender glTF export failed")


if __name__ == "__main__":
    main()
