"""Tactile materials, small graphic details and utility shapes for the lounge."""

from math import pi
import bpy as b
from real2sim.backends.blender.art import (
    S,
    mat,
    noise,
    rgba,
    finish,
    lathe,
    empty,
    tube,
)


def group(name, pos, parent=None, angle=0):
    root = empty(name, pos)
    root.parent = parent
    root.rotation_euler.z = angle
    return root


def line(name, a, z, thickness, m, parent=None):
    return tube(name, [a, z], thickness, m, parent, 2, False)


def letters(text, pos, size, m, parent=None, rot=(0, 0, 0), shear=0):
    data = b.data.curves.new("Letterpress", type="FONT")
    data.body = text
    data.align_x = "CENTER"
    data.align_y = "CENTER"
    data.size = size
    data.resolution_u = 6
    data.shear = shear
    ob = b.data.objects.new(text, data)
    S.collection.objects.link(ob)
    ob.location = pos
    ob.rotation_euler = rot
    return finish(ob, "Printed " + text, m, parent, False)


def disk(name, pos, r, h, m, parent=None, edge=0.001, n=64):
    e = min(r * 0.3, h * 0.36, edge)
    return lathe(
        name,
        [(0.0001, 0), (r - e, 0), (r, e), (r, h - e), (r - e, h), (0.0001, h)],
        m,
        parent,
        n,
        pos,
    )


def fabric(name, col, coarse=0.0004):
    m = mat(name, col, 0.87, **{"Sheen Weight": 0.18, "Sheen Roughness": 0.61})
    nd = m.node_tree.nodes
    wire = m.node_tree.links.new
    coords = nd.new("ShaderNodeTexCoord")
    tex = nd.new("ShaderNodeTexNoise")
    wire(coords.outputs["Object"], tex.inputs[0])
    tex.inputs["Scale"].default_value = 490
    tex.inputs["Detail"].default_value = 2.4
    ramp = nd.new("ShaderNodeValToRGB")
    c = rgba(col)
    for weight, k in zip([0.54, 1.38], ramp.color_ramp.elements):
        k.color = [min(1, x * weight) for x in c[:3]] + [1.0]
    wire(tex.outputs[0], ramp.inputs[0])
    p = nd.get("Principled BSDF")
    wire(ramp.outputs[0], p.inputs["Base Color"])
    bump = nd.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = coarse
    bump.inputs["Strength"].default_value = 0.46
    wire(tex.outputs[0], bump.inputs["Height"])
    wire(bump.outputs[0], p.inputs["Normal"])
    return m


def timber(path):
    m = mat(
        "Smoked walnut tabletop",
        "442A1C",
        0.36,
        **{"Coat Weight": 0.038, "Coat Roughness": 0.31},
    )
    nd = m.node_tree.nodes
    wire = m.node_tree.links.new
    p = nd.get("Principled BSDF")
    tex = nd.new("ShaderNodeTexImage")
    tex.image = b.data.images.load(str(path))
    tex.projection = "BOX"
    tex.projection_blend = 0.1
    coord = nd.new("ShaderNodeTexCoord")
    mp = nd.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (0.91, 1.12, 0.08)
    mp.inputs["Rotation"].default_value[2] = pi / 2
    wire(coord.outputs["Generated"], mp.inputs[0])
    wire(mp.outputs[0], tex.inputs[0])
    wire(tex.outputs[0], p.inputs["Base Color"])
    bump = nd.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = 0.00042
    bump.inputs["Strength"].default_value = 0.27
    wire(tex.outputs[0], bump.inputs["Height"])
    wire(bump.outputs[0], p.inputs["Normal"])
    ramp = nd.new("ShaderNodeMapRange")
    ramp.inputs[1].default_value = 0.03
    ramp.inputs[2].default_value = 0.20
    ramp.inputs[3].default_value = 0.41
    ramp.inputs[4].default_value = 0.29
    wire(tex.outputs[0], ramp.inputs[0])
    wire(ramp.outputs[0], p.inputs["Roughness"])
    return m


ink = mat("Carbon ink", "28272A", 0.47)
cream = mat("Ivory paper", "F2E8D1", 0.68)
copper = mat("Ochre lacquer", "BD622D", 0.43)
sage = mat("Eucalyptus", "355954", 0.45)
brass = mat("Aged brass", "C99451", 0.32, 0.78)
steel = mat("Spun stainless | 18-10", "D3D7DB", 0.195, 1)
walnut = noise(mat("Walnut joinery", "684331", 0.38), "432614", "845433", 5, 0.0007)
ceramic = mat("Ivory stoneware", "EBE1C9", 0.29, **{"Coat Weight": 0.28})
