"""Kitchen-specific colour and material choices."""

from math import pi
import bpy as b
from real2sim.backends.blender.art import mat
from .spec import ROOT


def wood():
    m = mat("Natural oak | Poly Haven 03", "e7cfa5", 0.37)
    nodes = m.node_tree.nodes
    wire = m.node_tree.links.new
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = b.data.images.load(str(ROOT / "textures/oak_veneer_03.jpg"))
    tex.projection = "BOX"
    tex.projection_blend = 0.16
    c = nodes.new("ShaderNodeTexCoord")
    mp = nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value[2] = pi / 2
    mp.inputs["Scale"].default_value = (1, 0.84, 0.19)
    wire(c.outputs["Generated"], mp.inputs["Vector"])
    wire(mp.outputs[0], tex.inputs["Vector"])
    p = nodes.get("Principled BSDF")
    adj = nodes.new("ShaderNodeBrightContrast")
    adj.inputs["Contrast"].default_value = 0.34
    adj.inputs["Bright"].default_value = -0.085
    wire(tex.outputs[0], adj.inputs[0])
    wire(adj.outputs[0], p.inputs[0])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.18
    bump.inputs["Distance"].default_value = 0.001
    wire(tex.outputs[0], bump.inputs["Height"])
    wire(bump.outputs[0], p.inputs["Normal"])
    return m


oak = wood()
steel = mat("Brushed stainless steel", "d0d4d6", 0.22, 1)
china = mat("Porcelain", "fcfbf4", 0.21, 0, **{"Coat Weight": 0.3})
dark = mat("Rubber", "22262b", 0.48)
brass = mat("Satin brass", "c1975e", 0.26, 0.81)
green = mat("Sepal", "3f701d", 0.62)
