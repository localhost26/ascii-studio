#!/usr/bin/env python3
"""Animated, colored ASCII art from a character image.

Run ``python ascii_engine.py`` for the bundled demo, or pass a PNG/JPEG path.
The renderer samples an image into text cells, separates warm red cloth from the
rest of the figure, and animates that layer with wind, glints, and embers.
"""

from __future__ import annotations

import argparse
import math
import os
import random
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 1280, 800
CELL_W, CELL_H = 9, 12
ART_TOP = 30
ART_BOTTOM = 722
RAMP = " .,:;i1tfLCG08@"
PALETTES = {
    "ember": ((255, 91, 43), (255, 148, 68), (125, 70, 74)),
    "violet": ((174, 83, 255), (220, 151, 255), (91, 65, 127)),
    "ice": ((79, 187, 255), (159, 227, 255), (60, 100, 142)),
    "gold": ((234, 163, 42), (255, 219, 116), (129, 99, 54)),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", nargs="?", type=Path, default=HERE / "scarlet_warrior.png")
    parser.add_argument("--title", default="THE SCARLET REVENANT", help="Caption under the character")
    parser.add_argument("--headless", action="store_true", help="Render without a visible window")
    parser.add_argument("--seconds", type=float, default=0, help="Exit after this many seconds (0: until Esc)")
    parser.add_argument("--gif", type=Path, help="Record a short animated GIF")
    parser.add_argument("--screenshot", type=Path, help="Save a PNG of the final frame")
    parser.add_argument("--fps", type=int, default=30, help="Target frame rate")
    parser.add_argument("--scale", type=float, default=1.0, help="Display scale, e.g. 0.75")
    parser.add_argument("--fullscreen", dest="fullscreen", action="store_true", help="Fill the desktop display")
    parser.add_argument("--windowed", dest="fullscreen", action="store_false", help="Use a window")
    parser.add_argument("--zoom", type=float, default=1.0, help="Character width multiplier, e.g. 1.5")
    parser.add_argument("--mode", choices=("auto", "photo", "cutout"), default="auto",
                        help="Full photo, dark/transparent cutout, or automatic choice")
    parser.add_argument("--palette", choices=tuple(PALETTES), default="ember")
    parser.add_argument("--gif-width", type=int, default=640, help="GIF width, from 320 to 1280")
    parser.set_defaults(fullscreen=False)
    return parser.parse_args()


def load_image(path: Path, mode: str = "auto") -> Image.Image:
    if not path.is_file():
        raise SystemExit(f"Image not found: {path}\nPass a PNG/JPEG path, or keep scarlet_warrior.png beside this script.")
    image = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    pixels = np.asarray(image)
    alpha = pixels[:, :, 3]
    brightness = pixels[:, :, :3].max(axis=2)
    if mode == "photo":
        return image
    if mode == "auto":
        edge_alpha = np.concatenate((alpha[0], alpha[-1], alpha[:, 0], alpha[:, -1]))
        edge_brightness = np.concatenate((brightness[0], brightness[-1],
                                          brightness[:, 0], brightness[:, -1]))
        has_clear_edge = np.mean(edge_alpha < 80) > 0.65
        has_black_edge = np.mean(edge_brightness < 28) > 0.8
        if not (has_clear_edge or has_black_edge):
            return image
    visible = (alpha > 20) & (brightness > 17)
    if not visible.any():
        raise SystemExit("The source image has no visible subject.")
    ys, xs = np.where(visible)
    pad_x = max(8, round(image.width * 0.025))
    pad_y = max(8, round(image.height * 0.025))
    box = (
        max(0, int(xs.min()) - pad_x), max(0, int(ys.min()) - pad_y),
        min(image.width, int(xs.max()) + pad_x + 1),
        min(image.height, int(ys.max()) + pad_y + 1),
    )
    return image.crop(box)


def make_cells(image: Image.Image) -> tuple[np.ndarray, np.ndarray, int, int]:
    max_rows = (ART_BOTTOM - ART_TOP) // CELL_H
    max_cols = (WIDTH - 90) // CELL_W
    aspect = image.width / image.height
    cols = round(aspect * max_rows * CELL_H / CELL_W)
    if cols <= max_cols:
        rows = max_rows
        cols = max(8, cols)
    else:
        cols = max_cols
        rows = max(8, round(cols * CELL_W / (aspect * CELL_H)))
    sampled = image.resize((cols, rows), Image.Resampling.LANCZOS)
    rgba = np.asarray(sampled).astype(np.float32)
    # Gamma lifting keeps dark painted details visible after they become glyphs.
    rgb = np.power(rgba[:, :, :3] / 255.0, 0.58) * 255.0
    alpha = rgba[:, :, 3] / 255
    # A black or transparent background is ignored. Other backgrounds will
    # appear as ASCII too; using a cutout gives the cleanest silhouette.
    strength = rgb.max(axis=2) * alpha
    luminance = (0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]) * alpha
    detail = np.maximum(luminance, strength * 0.68)
    indices = np.clip((detail / 255 * (len(RAMP) - 1)).astype(np.int32), 0, len(RAMP) - 1)
    indices[strength < 28] = 0
    return indices, rgb.astype(np.uint8), cols, rows


def draw_gradient(pygame, canvas):
    for y in range(HEIGHT):
        v = y / HEIGHT
        color = (round(3 + 8 * v), round(5 + 3 * v), round(11 + 7 * v))
        pygame.draw.line(canvas, color, (0, y), (WIDTH, y))
    # Sparse guide marks give the frame a quiet terminal aesthetic.
    for x in range(40, WIDTH, 80):
        pygame.draw.line(canvas, (14, 17, 27), (x, 35), (x, HEIGHT - 73), 1)
    for y in range(42, HEIGHT - 68, 60):
        pygame.draw.line(canvas, (14, 17, 27), (35, y), (WIDTH - 35, y), 1)


def prepare_layers(pygame, image: Image.Image, font):
    indices, rgb, cols, rows = make_cells(image)
    x0 = (WIDTH - cols * CELL_W) // 2
    y0 = ART_TOP + ((ART_BOTTOM - ART_TOP) - rows * CELL_H) // 2
    base = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    cloth = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    glints = []
    for row in range(rows):
        for col in range(cols):
            i = int(indices[row, col])
            if not i:
                continue
            ch = RAMP[i]
            r, g, b = map(int, rgb[row, col])
            # Preserve image color but lift deep shadows for legibility.
            color = (min(255, round(r * 0.91 + 15)),
                     min(255, round(g * 0.91 + 10)),
                     min(255, round(b * 0.91 + 12)))
            is_cloth = r > 26 and r > g * 1.28 and r > b * 1.17
            target = cloth if is_cloth else base
            pos = (x0 + col * CELL_W, y0 + row * CELL_H)
            target.blit(font.render(ch, True, color), pos)
            if not is_cloth and i >= 10 and max(r, g, b) > 125:
                glints.append((pos, ch))
    return base, cloth, glints, y0, rows


@dataclass
class Ember:
    x: float
    y: float
    vx: float
    vy: float
    phase: float
    size: int


def new_ember(rng: random.Random, anywhere: bool = False) -> Ember:
    return Ember(
        x=rng.uniform(120, WIDTH - 120),
        y=rng.uniform(65, HEIGHT - 90) if anywhere else HEIGHT - 90,
        vx=rng.uniform(-18, 17),
        vy=rng.uniform(-36, -10),
        phase=rng.uniform(0, math.tau),
        size=rng.choice((1, 1, 1, 2)),
    )


def main() -> None:
    args = parse_args()
    if args.headless:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    import pygame

    pygame.init()
    rng = random.Random(7863)
    image = load_image(args.image, args.mode)
    scale = max(0.25, min(2.0, args.scale))
    if args.fullscreen and not args.headless:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        display_size = screen.get_size()
    else:
        display_size = (round(WIDTH * scale), round(HEIGHT * scale))
        screen = pygame.display.set_mode(display_size)
    if display_size != (WIDTH, HEIGHT):
        display_scale = min(display_size[0] / WIDTH, display_size[1] / HEIGHT)
        fit_size = (round(WIDTH * display_scale), round(HEIGHT * display_scale))
        fitted = pygame.Surface(fit_size).convert()
        fit_pos = ((display_size[0] - fit_size[0]) // 2,
                   (display_size[1] - fit_size[1]) // 2)
        screen.fill((0, 0, 0))
    pygame.display.set_caption("ASCII Animation Engine | Esc to quit | Space to pause")
    font = pygame.font.SysFont("dejavusansmono", CELL_H, bold=True)
    title_font = pygame.font.SysFont("dejavusansmono", 22, bold=True)
    small_font = pygame.font.SysFont("dejavusansmono", 12)
    base, cloth, glints, art_y, art_rows = prepare_layers(pygame, image, font)
    zoom = max(0.75, min(2.0, args.zoom))
    layer_width = WIDTH
    layer_offset = 0
    if zoom != 1.0:
        layer_width = round(WIDTH * zoom)
        layer_offset = (WIDTH - layer_width) // 2
        base = pygame.transform.scale(base, (layer_width, HEIGHT))
        cloth = pygame.transform.scale(cloth, (layer_width, HEIGHT))
        glints = [((round(pos[0] * zoom) + layer_offset, pos[1]), ch)
                  for pos, ch in glints]
    background = pygame.Surface((WIDTH, HEIGHT))
    draw_gradient(pygame, background)
    frame = pygame.Surface((WIDTH, HEIGHT))
    particle_colors = PALETTES[args.palette]
    ember_glyphs = {
        (ch, col): small_font.render(ch, True, col)
        for ch in (".", "+", "*")
        for col in particle_colors
    }
    bright_glyphs = {ch: font.render(ch, True, (255, 245, 221)) for _, ch in glints}
    embers = [new_ember(rng, True) for _ in range(105)]
    clock = pygame.time.Clock()
    elapsed = 0.0
    paused = False
    captures = []
    capture_every = 1 / 12
    next_capture = 0.0
    max_gif_frames = min(120, max(48, math.ceil(args.seconds * 12) + 1))
    gif_width = max(320, min(1280, args.gif_width))
    gif_height = round(gif_width * HEIGHT / WIDTH)
    running = True
    while running:
        dt = min(clock.tick(max(1, args.fps)) / 1000, 0.05)
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
                paused = not paused
        if not paused:
            elapsed += dt
            for ember in embers:
                ember.x += (ember.vx + math.sin(elapsed * 1.7 + ember.phase) * 8) * dt
                ember.y += ember.vy * dt
                if ember.y < 40 or ember.x < 35 or ember.x > WIDTH - 35:
                    ember.__dict__.update(new_ember(rng).__dict__)

        t = elapsed
        frame.blit(background, (0, 0))
        bob = round(math.sin(t * 1.2) * 2)
        frame.blit(base, (layer_offset, bob))
        # Independent text rows bend the red layer into a soft cloth wave.
        for row in range(art_rows):
            y = art_y + row * CELL_H
            height = min(CELL_H, HEIGHT - y)
            if height <= 0:
                continue
            wave = (math.sin(t * 1.65 + row * 0.23) * 7
                    + math.sin(t * 2.35 + row * 0.41) * 3)
            frame.blit(cloth, (layer_offset + round(wave), y + bob),
                       (0, y, layer_width, height))

        # Individual bright text cells glint at different moments.
        if glints:
            for _ in range(min(44, len(glints))):
                pos, ch = glints[rng.randrange(len(glints))]
                if rng.random() < 0.35 + 0.25 * math.sin(t * 2.2):
                    frame.blit(bright_glyphs[ch], (pos[0], pos[1] + bob))

        for ember in embers:
            pulse = 0.5 + 0.5 * math.sin(t * 3.2 + ember.phase)
            palette = particle_colors[1] if pulse > 0.7 else (particle_colors[0] if pulse > 0.3 else particle_colors[2])
            ch = "*" if ember.size == 2 else ("+" if pulse > 0.75 else ".")
            frame.blit(ember_glyphs[(ch, palette)], (round(ember.x), round(ember.y)))

        title = title_font.render(args.title.upper(), True, (217, 183, 169))
        title_pos = ((WIDTH - title.get_width()) // 2, HEIGHT - 63)
        frame.blit(title, title_pos)
        pygame.draw.line(frame, (100, 42, 46), (WIDTH // 2 - 190, HEIGHT - 73),
                         (WIDTH // 2 + 190, HEIGHT - 73))
        footer = small_font.render("GENERATIVE ASCII  /  ESC EXIT  /  SPACE PAUSE", True, (98, 98, 110))
        frame.blit(footer, ((WIDTH - footer.get_width()) // 2, HEIGHT - 28))
        if display_size == (WIDTH, HEIGHT):
            screen.blit(frame, (0, 0))
        else:
            pygame.transform.scale(frame, fit_size, fitted)
            screen.blit(fitted, fit_pos)
        pygame.display.flip()

        if args.gif and len(captures) < max_gif_frames and elapsed >= next_capture:
            captures.append(Image.frombytes("RGB", (WIDTH, HEIGHT), pygame.image.tobytes(frame, "RGB"))
                            .resize((gif_width, gif_height), Image.Resampling.BILINEAR))
            next_capture += capture_every
        if args.seconds > 0 and elapsed >= args.seconds:
            running = False

    if args.screenshot:
        args.screenshot.parent.mkdir(parents=True, exist_ok=True)
        pygame.image.save(frame, args.screenshot)
        print(f"Saved screenshot: {args.screenshot}")
    if args.gif and captures:
        args.gif.parent.mkdir(parents=True, exist_ok=True)
        captures[0].save(args.gif, save_all=True, append_images=captures[1:], duration=83,
                         loop=0, optimize=True)
        print(f"Saved animation: {args.gif} ({len(captures)} frames)")
    pygame.quit()


if __name__ == "__main__":
    main()
