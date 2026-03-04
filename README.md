# SmashConverter Studio

A centralized GUI tool for automating the extraction, conversion, and previewing of Super Smash Bros. Ultimate models and animations for use in Unity and other 3D software.

This tool runs [Blender](https://www.blender.org/) headlessly in the background to handle the complex file conversions, allowing you to batch-process hundreds of animations with a single click.

## Features

SmashConverter Studio includes three main tools in a single tabbed interface:

1. 🎮 **FBX Batch Exporter**
   - Converts raw `.nuanmb` animation files into standard, skeleton-only `.fbx` animation clips.
   - Batch processes entire folders automatically.

2. 📦 **Unity Package Exporter (Recommended)**
   - Creates a self-contained, drop-in ready folder for Unity.
   - Converts `.nutexb` files to `.png`.
   - Replaces custom Smash shader nodes with a standard Principled BSDF material.
   - Embeds textures directly into the Model FBX.
   - Exports all animations as separate FBX clips.
   - Generates a `README.txt` with step-by-step Unity import instructions.

3. 🎬 **Animation Previewer**
   - Takes your exported FBX animations and generates a single `.blend` file.
   - Attaches all animations as NLA (Non-Linear Animation) tracks.
   - Perfect for visually inspecting and tweaking animations inside Blender before export.

## Requirements

1. **Python 3.9+**
2. **Blender 4.0+** (Tested on 4.4)
3. **[smash-ultimate-blender](https://github.com/ssbh-lib/smash-ultimate-blender) Addon**
   - You must install and enable this addon in your Blender installation for the scripts to work.

## Installation

1. Clone or download this repository.
2. Install the required Python GUI library:
   ```cmd
   pip install customtkinter
   ```
3. Run the application:
   ```cmd
   python main.py
   ```

## Usage

1. Launch `main.py`.
2. **Global Settings:** At the top right, select the path to your `blender.exe`.
3. Choose a tab depending on what you want to do.
4. Select the path to the character's model (`.numdlb` folder) and animations (`.nuanmb` folder).
5. Click **Run** and watch the real-time log output at the bottom!

*Note: Your paths and settings are automatically saved locally, so you don't need to re-enter them next time.*

## Credits

- Built on top of the incredible [smash-ultimate-blender](https://github.com/ssbh-lib/smash-ultimate-blender) addon by ssbh-lib.
