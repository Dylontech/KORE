"""Convert Kore's 3D model for the panel's Avatar3D.qml.

Usage: python tools/avatar3d.py 3D/kore_avatar.html
Accepts the HTML viewer with the embedded model, or a .vrm or .glb file.
Needs the packages qt6-quick3d and assimp.
"""
import base64
import json
import re
import shutil
import struct
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

OUTPUT = Path(__file__).resolve().parents[1] / "ui/quickshell/avatar3d"


def read_model(path):
    data = path.read_bytes()
    if path.suffix == ".html":
        embedded = re.search(rb'<script id="vrm"[^>]*>([^<]+)</script>', data)
        if not embedded:
            sys.exit(f"{path} no contiene un modelo VRM.")
        data = base64.b64decode(embedded[1])
    if data[:4] != b"glTF":
        sys.exit(f"{path} no es un modelo VRM o GLB.")
    return data


def read_gltf(data):
    size = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + size])


def toon_materials(gltf):
    """Return the anime shading that balsam drops. The eyes and mouth stay without shadows."""
    materials = {}
    for material in gltf["materials"]:
        toon = material.get("extensions", {}).get("VRMC_materials_mtoon")
        if not toon or "_FACE" in material["name"] or "_EYE" in material["name"]:
            continue
        outlined = toon.get("outlineWidthMode", "none") != "none"
        materials[material["name"]] = {
            "base": material["pbrMetallicRoughness"].get("baseColorFactor", [1, 1, 1, 1])[:3],
            "shade": toon.get("shadeColorFactor", [0, 0, 0]),
            "shine": material.get("emissiveFactor", [0, 0, 0]),
            "shift": toon.get("shadingShiftFactor", 0),
            "toony": toon.get("shadingToonyFactor", 0.9),
            "cutoff": material.get("alphaCutoff", 0.5) if material.get("alphaMode") == "MASK" else 0,
            "outline": toon.get("outlineWidthFactor", 0) if outlined else 0,
            "line": toon.get("outlineColorFactor", [0, 0, 0]),
        }
    return materials


def hair_springs(gltf):
    """Return the hair physics; the skirt is outside the panel's view."""
    nodes = gltf["nodes"]
    physics = gltf.get("extensions", {}).get("VRMC_springBone", {})
    chains, used = [], set()
    for spring in physics.get("springs", []):
        if spring.get("name") != "Hair":
            continue
        joints = spring["joints"]
        used.update(index for group in spring.get("colliderGroups", [])
                    for index in physics["colliderGroups"][group]["colliders"])
        chains.append([{
            "name": nodes[joint["node"]]["name"],
            "position": nodes[joint["node"]].get("translation", [0, 0, 0]),
            "rotation": nodes[joint["node"]].get("rotation", [0, 0, 0, 1]),
            "tail": nodes[child["node"]].get("translation", [0, 0, 0]),
            "stiffness": joint.get("stiffness", 1),
            "drag": joint.get("dragForce", 0.5),
            "gravity": [axis * joint.get("gravityPower", 0) for axis in joint.get("gravityDir", [0, -1, 0])],
            "radius": joint.get("hitRadius", 0),
        } for joint, child in pairwise(joints)])
    # VRoid Studio only exports spheres.
    spheres = [{"name": nodes[item["node"]]["name"], **item["shape"]["sphere"]}
               for index, item in enumerate(physics.get("colliders", []))
               if index in used and "sphere" in item["shape"]]
    return {"chains": chains, "spheres": spheres}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    model = read_model(Path(sys.argv[1]))
    balsam = shutil.which("balsam") or shutil.which("balsam", path="/usr/lib/qt6/bin")
    if not balsam:
        sys.exit("Falta balsam: instala qt6-quick3d y assimp.")
    with TemporaryDirectory() as temp:
        source, result = Path(temp, "kore.glb"), Path(temp, "out")
        source.write_bytes(model)
        # The file name becomes the QML type: Kore.
        run = subprocess.run([balsam, "-o", result, source], capture_output=True, text=True, check=False)
        if not (result / "Kore.qml").is_file():
            sys.exit(f"balsam no pudo convertir el modelo (¿falta assimp?):\n{run.stdout}{run.stderr}")
        gltf = read_gltf(model)
        (result / "Hair.js").write_text(f".pragma library\nvar springs = {json.dumps(hair_springs(gltf))};\n")
        (result / "Toon.js").write_text(f".pragma library\nvar materials = {json.dumps(toon_materials(gltf))};\n")
        shutil.rmtree(OUTPUT, ignore_errors=True)
        shutil.copytree(result, OUTPUT)
    print(f"Modelo listo en {OUTPUT}")


if __name__ == "__main__":
    main()
