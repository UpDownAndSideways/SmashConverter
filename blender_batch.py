"""
blender_batch.py — Blender headless script for SmashConverter.
Called by the SmashConverter GUI via:
    blender --background --python blender_batch.py -- <model_folder> <anim_folder> <output_folder>

Imports the .numdlb model, then for each .nuanmb file imports the animation
onto the skeleton and exports a Unity-ready .fbx.
"""
import sys
import os
import time
import traceback

# ── Parse CLI args (everything after "--") ────────────────────────────────────
argv = sys.argv
args = argv[argv.index("--") + 1:] if "--" in argv else []

if len(args) < 3:
    print("ERROR: Usage: blender --background --python blender_batch.py -- <model_folder> <anim_folder> <output_folder>")
    sys.exit(1)

MODEL_FOLDER  = args[0]
ANIM_FOLDER   = args[1]
OUTPUT_FOLDER = args[2]

print(f"MODEL_FOLDER:  {MODEL_FOLDER}")
print(f"ANIM_FOLDER:   {ANIM_FOLDER}")
print(f"OUTPUT_FOLDER: {OUTPUT_FOLDER}")

# ── Blender imports (only available inside Blender) ───────────────────────────
import bpy

# ── Enable the smash-ultimate-blender addon ───────────────────────────────────
try:
    bpy.ops.preferences.addon_enable(module='smash-ultimate-blender')
    print("ADDON_READY")
except Exception as e:
    print(f"ERROR: Could not enable smash-ultimate-blender addon: {e}")
    print("Make sure the addon is installed in Blender.")
    sys.exit(1)

# ── Clear default scene ──────────────────────────────────────────────────────
bpy.ops.wm.read_homefile(use_empty=True)
# Re-enable addon after homefile read (it resets addons)
bpy.ops.preferences.addon_enable(module='smash-ultimate-blender')


# ── Step 1: Import the model / skeleton ──────────────────────────────────────
print(f"STEP: Importing model from {MODEL_FOLDER}...")
start = time.time()

try:
    ssp = bpy.context.scene.sub_scene_properties

    # Scan the model folder for required files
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

    if not ssp.model_import_numdlb_file_name:
        print("ERROR: No .numdlb file found in model folder")
        sys.exit(1)

    bpy.ops.sub.model_importer()
    print(f"IMPORT_MODEL_OK ({time.time() - start:.1f}s)")

except Exception as e:
    print(f"ERROR: Failed to import model: {e}")
    traceback.print_exc()
    sys.exit(1)


# ── Find the armature ────────────────────────────────────────────────────────
armature = None
for obj in bpy.data.objects:
    if obj.type == 'ARMATURE':
        armature = obj
        break

if armature is None:
    print("ERROR: No armature found after model import")
    sys.exit(1)

print(f"ARMATURE: {armature.name} ({len(armature.data.bones)} bones)")

# Select and activate the armature
bpy.ops.object.select_all(action='DESELECT')
armature.select_set(True)
bpy.context.view_layer.objects.active = armature


# ── Step 2: Process each animation ──────────────────────────────────────────
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

anims = sorted(f for f in os.listdir(ANIM_FOLDER) if f.lower().endswith('.nuanmb'))
total = len(anims)
print(f"ANIM_COUNT: {total}")

success = 0
failed = 0

for idx, anim_name in enumerate(anims, start=1):
    anim_path = os.path.join(ANIM_FOLDER, anim_name)
    out_name  = os.path.splitext(anim_name)[0] + '.fbx'
    out_path  = os.path.join(OUTPUT_FOLDER, out_name)

    print(f"CONVERT: [{idx}/{total}] {anim_name}")

    try:
        # Clear existing animation data
        if armature.animation_data:
            armature.animation_data_clear()

        # Make sure armature is selected and active
        bpy.ops.object.select_all(action='DESELECT')
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
        bpy.ops.object.mode_set(mode='OBJECT')

        # Import this animation onto the armature
        bpy.ops.sub.import_anim(
            filepath=anim_path,
            include_transform_track=True,
            include_material_track=False,
            include_visibility_track=False,
            first_blender_frame=0,
        )

        # Export FBX (animation only — keeps filesize small)
        bpy.ops.export_scene.fbx(
            filepath=out_path,
            use_selection=True,
            object_types={'ARMATURE'},
            bake_anim=True,
            bake_anim_use_all_actions=False,
            bake_anim_use_nla_strips=False,
            add_leaf_bones=False,
            primary_bone_axis='Y',
            secondary_bone_axis='X',
            apply_unit_scale=True,
            path_mode='STRIP',
        )

        if os.path.isfile(out_path):
            size_kb = os.path.getsize(out_path) / 1024
            print(f"OK: {out_name} ({size_kb:.1f} KB)")
            success += 1
        else:
            print(f"FAIL: FBX not created")
            failed += 1

    except Exception as e:
        print(f"FAIL: {e}")
        traceback.print_exc()
        failed += 1

# ── Summary ──────────────────────────────────────────────────────────────────
print(f"DONE: {success} converted, {failed} failed out of {total}")
