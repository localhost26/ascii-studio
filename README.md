ASCII STUDIO
============

Turn a photo into looping, colored ASCII animation.

Ubuntu launch:
    bash run_studio.sh

The launcher installs the Python packages on its first run, starts a local
server, and tries to open the interface in your browser. If your default
browser does not launch, open the "ASCII Studio: http://127.0.0.1:.../"
address printed in the terminal.

In the interface:
    1. Choose or drag in a PNG, JPG, WebP, BMP, or TIFF photo.
    2. Set the caption, image treatment, particle color, artwork width,
       loop length, and GIF size.
    3. Press Generate animation.
    4. Download the GIF or PNG, or press Play fullscreen for live playback.

Auto detect uses a dark/transparent-background cutout when possible and
otherwise renders the whole photo. Press Esc to close fullscreen playback.

The app serves only on 127.0.0.1. Uploaded photos and renders stay on this
computer. Generated files are also stored in the generated/ folder.
