"""
create_test_blend.py — Blender headless script for AnimPreview.
Called by the GUI via:
    blender --background --python create_test_blend.py -- <model_folder> <fbx_folder> <blend_output> <anim1.fbx> <anim2.fbx> ...

Imports the model, then imports each specified FBX animation as an NLA track.
"""
import os
import sys
import time
import traceback

argv = sys.argv
args = argv[argv.index("--") + 1:] if "--" in argv else []

if len(args) < 4:
    print("ERROR: Usage: blender --python create_test_blend.py -- <model_folder> <fbx_folder> <blend_output> <anim1.fbx> ...")
    sys.exit(1)

MODEL_FOLDER = args[0]
FBX_FOLDER   = args[1]
BLEND_OUTPUT = args[2]
ANIM_FILES   = args[3:]

import bpy

# ── Enable addon ─────────────────────────────────────────────────────────────
bpy.ops.preferences.addon_enable(module='smash-ultimate-blender')
bpy.ops.wm.read_homefile(use_empty=True)
bpy.ops.preferences.addon_enable(module='smash-ultimate-blender')

# ── Import model ─────────────────────────────────────────────────────────────
print("STEP: Importing model...")
ssp = bpy.context.scene.sub_scene_properties
ssp.model_import_folder_path = MODEL_FOLDER + os.sep
ssp.model_import_numdlb_file_name = ''
ssp.model_import_nusktb_file_name = ''
ssp.model_import_numshb_file_name = ''
ssp.model_import_numatb_file_name = ''
ssp.model_import_nuhlpb_file_name = ''

for fname in os.listdir(MODEL_FOLDER):
    ext = os.path.splitext(fname)[1].lower()
    if ext == '.numdlb':
        ssp.model_import_numdlb_file_name = fname
    elif ext == '.nusktb':
        ssp.model_import_nusktb_file_name = fname
    elif ext == '.numshb':
        ssp.model_import_numshb_file_name = fname
    elif ext == '.numatb':
        ssp.model_import_numatb_file_name = fname
    elif ext == '.nuhlpb':
        ssp.model_import_nuhlpb_file_name = fname

bpy.ops.sub.model_importer()
print("OK: Model imported")

# Find armature
armature = None
for obj in bpy.data.objects:
    if obj.type == 'ARMATURE':
        armature = obj
        break

if not armature:
    print("ERROR: No armature found")
    sys.exit(1)

print(f"ARMATURE: {armature.name} ({len(armature.data.bones)} bones)")

# ── Import FBX animations ───────────────────────────────────────────────────
total = len(ANIM_FILES)
print(f"ANIM_COUNT: {total}")
loaded = 0

for idx, fbx_name in enumerate(ANIM_FILES, 1):
    fbx_path = os.path.join(FBX_FOLDER, fbx_name)
    action_name = os.path.splitext(fbx_name)[0]

    if not os.path.isfile(fbx_path):
        print(f"SKIP: [{idx}/{total}] {fbx_name} (not found)")
        continue

    print(f"IMPORT: [{idx}/{total}] {action_name}")

    bpy.ops.import_scene.fbx(filepath=fbx_path)

    # Steal the action from the imported armature
    imported_arma = None
    for obj in bpy.context.selected_objects:
        if obj.type == 'ARMATURE' and obj != armature:
            imported_arma = obj
            break

    if imported_arma and imported_arma.animation_data and imported_arma.animation_data.action:
        action = imported_arma.animation_data.action
        action.name = action_name

        if not armature.animation_data:
            armature.animation_data_create()

        track = armature.animation_data.nla_tracks.new()
        track.name = action_name
        strip = track.strips.new(action_name, int(action.frame_range[0]), action)
        track.mute = True
        loaded += 1

    # Clean up imported objects
    if imported_arma:
        bpy.data.objects.remove(imported_arma, do_unlink=True)
    for obj in list(bpy.context.selected_objects):
        if obj != armature:
            bpy.data.objects.remove(obj, do_unlink=True)

# Activate the first animation
if armature.animation_data and armature.animation_data.nla_tracks:
    first_track = armature.animation_data.nla_tracks[0]
    first_track.mute = False
    if first_track.strips:
        armature.animation_data.action = first_track.strips[0].action
        bpy.context.scene.frame_start = int(first_track.strips[0].action.frame_range[0])
        bpy.context.scene.frame_end = int(first_track.strips[0].action.frame_range[1])

bpy.ops.object.select_all(action='DESELECT')
armature.select_set(True)
bpy.context.view_layer.objects.active = armature

bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUTPUT)
print(f"SAVED: {BLEND_OUTPUT}")
print(f"DONE: {loaded} animations loaded out of {total}")
