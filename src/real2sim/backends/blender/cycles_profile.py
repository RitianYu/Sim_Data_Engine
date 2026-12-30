"""VTT sampling for static rooms and animated demonstrations."""

import os

import bpy


def configure(scene, samples):
    scene.render.engine = "CYCLES"
    scene.render.film_transparent = False
    cy = scene.cycles
    # Adapted Cycles settings from the submission identified in third_party/vtt.
    cy.samples = samples
    cy.time_limit = 0
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.0115
    cy.adaptive_min_samples = min(cy.samples, 40)
    cy.use_denoising = True
    cy.max_bounces = 16
    cy.diffuse_bounces = 4
    cy.glossy_bounces = 7
    cy.transmission_bounces = 14
    cy.transparent_max_bounces = 20
    cy.volume_bounces = 2
    cy.caustics_refractive = False
    cy.caustics_reflective = False
    cy.sample_clamp_indirect = 6
    cy.sample_clamp_direct = 45
    cy.blur_glossy = 0.45
    cy.filter_width = 1.234
    cy.use_auto_tile = False

    cy.device = "CPU"
    if os.environ.get("CUDA_VISIBLE_DEVICES"):
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "CUDA"
        prefs.refresh_devices()
        for dev in prefs.devices:
            dev.use = dev.type == "CUDA"
        if not any(dev.use for dev in prefs.devices):
            raise RuntimeError("Requested CUDA device is unavailable")
        cy.device = "GPU"
