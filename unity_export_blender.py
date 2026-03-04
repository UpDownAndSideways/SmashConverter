"""
unity_export_blender.py — Blender headless script that creates a self-contained
Unity-ready package with model (mesh + skeleton + textures) and all animations.

Called via:
    blender --background --python unity_export_blender.py -- <model_folder> <anim_folder> <output_folder> <character_name>

Output structure:
    <output_folder>/
    ├── Model/
    │   └── <name>.fbx          (mesh + armature + materials)
    ├── Textures/
    │   ├── <name>_col.png      (color maps)
    │   ├── <name>_nor.png      (normal maps)
    │   └── ...
    ├── Animations/
    │   ├── wait1.fbx           (skeleton-only animation clips)
    │   ├── run.fbx
    │   └── ...
    └── README.txt
"""
import os
import sys
import shutil
import time
import traceback

argv = sys.argv
args = argv[argv.index("--") + 1:] if "--" in argv else []

if len(args) < 4:
    print("ERROR: Usage: blender --python unity_export_blender.py -- <model_folder> <anim_folder> <output_folder> <character_name>")
    sys.exit(1)

MODEL_FOLDER  = args[0]
ANIM_FOLDER   = args[1]
OUTPUT_FOLDER = args[2]
CHAR_NAME     = args[3]

import bpy

# ── Enable addon ─────────────────────────────────────────────────────────────
bpy.ops.preferences.addon_enable(module='smash-ultimate-blender')
bpy.ops.wm.read_homefile(use_empty=True)
bpy.ops.preferences.addon_enable(module='smash-ultimate-blender')

# ── Create output directories ────────────────────────────────────────────────
model_dir = os.path.join(OUTPUT_FOLDER, "Model")
tex_dir   = os.path.join(OUTPUT_FOLDER, "Textures")
anim_dir  = os.path.join(OUTPUT_FOLDER, "Animations")
os.makedirs(model_dir, exist_ok=True)
os.makedirs(tex_dir, exist_ok=True)
os.makedirs(anim_dir, exist_ok=True)

# ── Step 1: Import the model ────────────────────────────────────────────────
print("STEP: Importing model...")
start = time.time()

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

if not ssp.model_import_numdlb_file_name:
    print("ERROR: No .numdlb file found in model folder")
    sys.exit(1)

bpy.ops.sub.model_importer()
print(f"OK: Model imported ({time.time() - start:.1f}s)")

# Find armature and mesh objects
armature = None
mesh_objects = []
for obj in bpy.data.objects:
    if obj.type == 'ARMATURE':
        armature = obj
    elif obj.type == 'MESH':
        mesh_objects.append(obj)

if armature is None:
    print("ERROR: No armature found after model import")
    sys.exit(1)

print(f"ARMATURE: {armature.name} ({len(armature.data.bones)} bones)")
print(f"MESHES: {len(mesh_objects)} mesh objects")


# ── Step 2: Convert .nutexb textures to PNG ──────────────────────────────────
print("STEP: Extracting textures...")
import subprocess as _sp

tex_count = 0
ultimate_tex = os.path.join(
    os.environ.get('APPDATA', ''),
    'Blender Foundation', 'Blender', '4.4', 'scripts', 'addons',
    'smash-ultimate-blender', 'dependencies', 'ultimate_tex', 'win', 'ultimate_tex_cli.exe'
)

# Always convert .nutexb → PNG via ultimate_tex_cli (most reliable)
if os.path.isfile(ultimate_tex):
    for f in os.listdir(MODEL_FOLDER):
        if f.lower().endswith('.nutexb'):
            nutexb_path = os.path.join(MODEL_FOLDER, f)
            png_name = os.path.splitext(f)[0] + '.png'
            png_path = os.path.join(tex_dir, png_name)
            try:
                _sp.run([ultimate_tex, nutexb_path, png_path], capture_output=True, check=True)
                print(f"  TEX: {png_name}")
                tex_count += 1
            except Exception as e:
                print(f"  TEX_FAIL: {png_name}: {e}")
else:
    # Fallback: save Blender images
    for img in bpy.data.images:
        if img.name in ('Viewer Node', 'Render Result'):
            continue
        if img.packed_file or img.filepath:
            out_name = os.path.splitext(img.name)[0] + '.png'
            out_path = os.path.join(tex_dir, out_name)
            try:
                img.save_render(filepath=out_path)
                print(f"  TEX: {out_name}")
                tex_count += 1
            except Exception as e:
                print(f"  TEX_FAIL: {out_name}: {e}")

print(f"OK: {tex_count} textures exported")


# ── Step 3: Convert materials to Principled BSDF for Unity ───────────────────
# The addon uses a custom "smash_ultimate_shader" node group that Unity can't read.
# We replace it with standard Principled BSDF and wire up _col, _nor, _prm textures.
print("STEP: Converting materials for Unity...")
mat_count = 0

for mat in bpy.data.materials:
    if not mat.use_nodes:
        continue

    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    # Collect all TEX_IMAGE nodes and what they connect to
    tex_images = {}  # category -> (node, image)
    for node in nodes:
        if node.type == 'TEX_IMAGE' and node.image:
            img_name = node.image.name.lower()
            # Classify by texture type based on filename
            if '_col' in img_name:
                tex_images['color'] = node
            elif '_nor' in img_name:
                tex_images['normal'] = node
            elif '_prm' in img_name:
                tex_images['prm'] = node
            elif 'eye' in img_name and 'col' in img_name:
                if 'color' not in tex_images:
                    tex_images['color'] = node

    # Update image file paths to point to exported PNGs and pack them
    # The addon creates _temp.png files and deletes them, so we must repoint
    # everything to our new tex_dir so they can go into the FBX embed.
    for img in bpy.data.images:
        if img.name in ('Viewer Node', 'Render Result'):
            continue
        
        # Strip _temp from the image name if present (e.g. skin_roy_001_col_temp -> skin_roy_001_col.png)
        clean_name = img.name.replace('_temp', '')
        png_name = os.path.splitext(clean_name)[0] + '.png'
        png_path = os.path.join(tex_dir, png_name)
        
        if os.path.isfile(png_path):
            img.filepath = png_path
            img.filepath_raw = png_path
            img.source = 'FILE'
            try:
                img.pack()
            except Exception:
                pass

    # Ensure all TEX_IMAGE nodes have their images set
    for node in nodes:
        if node.type == 'TEX_IMAGE' and node.image:
            pass # image paths updated globally above

    # Find the Material Output node
    output_node = None
    for node in nodes:
        if node.type == 'OUTPUT_MATERIAL' and node.is_active_output:
            output_node = node
            break
    if output_node is None:
        for node in nodes:
            if node.type == 'OUTPUT_MATERIAL':
                output_node = node
                break

    if output_node is None:
        continue

    # Remove the custom shader group node and its links
    group_nodes = [n for n in nodes if n.type == 'GROUP']
    for gn in group_nodes:
        nodes.remove(gn)

    # Create Principled BSDF
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = (0, 0)

    # Connect Principled BSDF → Material Output
    links.new(bsdf.outputs['BSDF'], output_node.inputs['Surface'])

    # Wire up color texture → Base Color
    if 'color' in tex_images:
        col_node = tex_images['color']
        col_node.location = (-400, 200)
        links.new(col_node.outputs['Color'], bsdf.inputs['Base Color'])
        links.new(col_node.outputs['Alpha'], bsdf.inputs['Alpha'])

    # Wire up normal map → Normal
    if 'normal' in tex_images:
        nor_node = tex_images['normal']
        nor_node.location = (-400, -200)
        # Need a Normal Map node between texture and BSDF
        normal_map = nodes.new('ShaderNodeNormalMap')
        normal_map.location = (-150, -200)
        links.new(nor_node.outputs['Color'], normal_map.inputs['Color'])
        links.new(normal_map.outputs['Normal'], bsdf.inputs['Normal'])

    # Wire up PRM texture (R=Metallic, G=Roughness, B=AO, A=Specular)
    if 'prm' in tex_images:
        prm_node = tex_images['prm']
        prm_node.location = (-400, -500)
        # Separate RGB to get individual channels
        sep_rgb = nodes.new('ShaderNodeSeparateColor')
        sep_rgb.location = (-150, -500)
        links.new(prm_node.outputs['Color'], sep_rgb.inputs['Color'])
        links.new(sep_rgb.outputs[0], bsdf.inputs['Metallic'])   # R → Metallic
        links.new(sep_rgb.outputs[1], bsdf.inputs['Roughness'])  # G → Roughness

    mat_count += 1
    print(f"  MAT: {mat.name} (col={'✓' if 'color' in tex_images else '✗'} nor={'✓' if 'normal' in tex_images else '✗'} prm={'✓' if 'prm' in tex_images else '✗'})")

print(f"OK: {mat_count} materials converted to Principled BSDF")


# ── Step 4: Export Model FBX ─────────────────────────────────────────────────
print("STEP: Exporting model FBX...")
model_fbx = os.path.join(model_dir, f"{CHAR_NAME}.fbx")

# Select armature and all meshes
bpy.ops.object.select_all(action='DESELECT')
armature.select_set(True)
for obj in mesh_objects:
    obj.select_set(True)
bpy.context.view_layer.objects.active = armature

bpy.ops.export_scene.fbx(
    filepath=model_fbx,
    use_selection=True,
    object_types={'ARMATURE', 'MESH'},
    mesh_smooth_type='FACE',
    bake_anim=False,
    add_leaf_bones=False,
    primary_bone_axis='Y',
    secondary_bone_axis='X',
    apply_unit_scale=True,
    path_mode='COPY',
    embed_textures=True,
    batch_mode='OFF',
)

if os.path.isfile(model_fbx):
    size_mb = os.path.getsize(model_fbx) / (1024 * 1024)
    print(f"OK: {CHAR_NAME}.fbx ({size_mb:.1f} MB)")
else:
    print(f"FAIL: Model FBX not created")


# ── Step 5: Export each animation ────────────────────────────────────────────
print("STEP: Exporting animations...")
anims = sorted(f for f in os.listdir(ANIM_FOLDER) if f.lower().endswith('.nuanmb'))
total = len(anims)
print(f"ANIM_COUNT: {total}")

success = 0
for idx, anim_name in enumerate(anims, 1):
    anim_path = os.path.join(ANIM_FOLDER, anim_name)
    out_name  = os.path.splitext(anim_name)[0] + '.fbx'
    out_path  = os.path.join(anim_dir, out_name)

    print(f"CONVERT: [{idx}/{total}] {anim_name}")

    try:
        # Clear existing animation
        if armature.animation_data:
            armature.animation_data_clear()

        # Select and activate the armature
        bpy.ops.object.select_all(action='DESELECT')
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
        bpy.ops.object.mode_set(mode='OBJECT')

        # Import animation onto the armature
        bpy.ops.sub.import_anim(
            filepath=anim_path,
            include_transform_track=True,
            include_material_track=False,
            include_visibility_track=False,
            first_blender_frame=0,
        )

        # Export animation-only FBX (armature only, no mesh)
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
            print(f"OK: {out_name}")
            success += 1
        else:
            print(f"FAIL: FBX not created")
    except Exception as e:
        print(f"FAIL: {e}")


# ── Step 6: Write README ────────────────────────────────────────────────────
readme_path = os.path.join(OUTPUT_FOLDER, "README.txt")
with open(readme_path, 'w', encoding='utf-8') as f:
    f.write(f"""=== {CHAR_NAME} — Unity Animation Package ===

This folder contains a self-contained character model with {success} animations, 
ready to import into Unity.

FOLDER STRUCTURE:
  Model/           → {CHAR_NAME}.fbx (mesh + skeleton + embedded textures)
  Textures/        → Extracted PNG textures (for reference / manual setup)
  Animations/      → {success} animation FBX files (skeleton-only clips)

UNITY IMPORT INSTRUCTIONS:

1. IMPORT THE PACKAGE
   • Drag the entire "{CHAR_NAME}" folder into your Unity project's Assets folder.
   • Unity will auto-import all FBX files.

2. CONFIGURE THE MODEL
   • Select Model/{CHAR_NAME}.fbx in the Project panel.
   • In the Inspector, go to the "Rig" tab:
     - Set Animation Type to "Generic" (recommended) or "Humanoid".
     - Click "Apply".
   • Go to the "Materials" tab:
     - Set Material Location to "Use Embedded Materials" or extract them.
     - Click "Apply".

3. CONFIGURE THE ANIMATIONS
   • Select any animation FBX in Animations/.
   • In the Inspector, go to the "Rig" tab:
     - Set Animation Type to "Generic" (same as the model).
     - Set Avatar Definition to "Copy From Other Avatar".
     - Drag the model's Avatar from Model/{CHAR_NAME}.fbx into the "Source" field.
     - Click "Apply".
   • Repeat for all animation FBXes (or multi-select them).

4. USE IN YOUR SCENE
   • Drag Model/{CHAR_NAME}.fbx into your scene.
   • Add an Animator component.
   • Create an Animator Controller and add animation clips from Animations/.
   • Play!

Generated by SmashConverter on {time.strftime('%Y-%m-%d %H:%M:%S')}
""")
print(f"OK: README.txt created")

print(f"DONE: {success} animations, {tex_count} textures, 1 model FBX")
