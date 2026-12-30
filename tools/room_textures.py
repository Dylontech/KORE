"""Draw the textures of Kore's room: wood, floor, wall and cloth.

Usage: python tools/room_textures.py [folder]
Needs numpy and Pillow. Each finish has three seamless images:
  *_color.jpg   what multiplies the color of the furniture
  *_normal.png  the relief
  *_detail.jpg  ambient occlusion (red) and roughness (green)
The result is always the same, so the images can be made again after a change.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SIZE = 512
FOLDER = Path(__file__).resolve().parents[1] / "ui/quickshell/room"
ROWS, COLUMNS = np.mgrid[0:SIZE, 0:SIZE] / SIZE


def noise(random, across, along=None):
    """Smooth noise that repeats without seams; the size of its spots is in pixels."""
    along = along or across
    spots = np.fft.fft2(random.standard_normal((SIZE, SIZE)))
    rows, columns = np.meshgrid(np.fft.fftfreq(SIZE), np.fft.fftfreq(SIZE), indexing="ij")
    spots *= np.exp(-2 * np.pi**2 * ((rows * across) ** 2 + (columns * along) ** 2))
    result = np.fft.ifft2(spots).real
    return result / result.std()


def blur(image, size):
    rows, columns = np.meshgrid(np.fft.fftfreq(SIZE), np.fft.fftfreq(SIZE), indexing="ij")
    return np.fft.ifft2(np.fft.fft2(image) * np.exp(-2 * np.pi**2 * size**2 * (rows**2 + columns**2))).real


def grain(random):
    """Fibers along the image, from 0 to 1."""
    wave = noise(random, 26, 150) * 2.4
    rings = 0.5 + 0.5 * np.sin(2 * np.pi * (ROWS * 7 + wave * 0.35))
    fibers = noise(random, 0.9, 40)
    return np.clip(0.55 + 0.22 * (rings - 0.5) + 0.11 * fibers, 0, 1), fibers


def wood(random):
    tone, fibers = grain(random)
    pores = np.clip(noise(random, 0.8, 9) - 1.7, 0, 1)
    height = tone * 0.5 + fibers * 0.05 - pores * 0.6
    color = np.stack([0.86 + 0.20 * tone, 0.82 + 0.25 * tone, 0.76 + 0.31 * tone], -1) - pores[..., None] * 0.12
    return color, height * 1.1, 0.50 + 0.16 * (1 - tone) + 0.2 * pores


def floor(random):
    """Eight boards, each one with its own tone and joints."""
    boards = 8
    tone, fibers = grain(random)
    row = np.minimum((ROWS * boards).astype(int), boards - 1)
    shift = random.integers(0, SIZE, boards)
    index = (np.arange(SIZE) + shift[row]) % SIZE
    tone, fibers = np.take_along_axis(tone, index, 1), np.take_along_axis(fibers, index, 1)
    shade = random.uniform(-0.09, 0.07, (boards, 2))
    joint = (shift[row] / SIZE + np.array([0, 0.5])[:, None, None] + COLUMNS) % 1
    half = (joint[0] < 0.5).astype(int)
    across = np.abs((ROWS * boards) % 1 - 0.5) * 2  # 1 in the gap
    along = np.minimum(np.abs(joint[0] - 0.5), np.minimum(joint[0], 1 - joint[0])) * SIZE
    gap = np.maximum(np.clip((across - 0.955) / 0.03, 0, 1), np.clip(1.8 - along, 0, 1))
    value = tone + shade[row, half]
    color = np.stack([0.86 + 0.20 * value, 0.82 + 0.25 * value, 0.76 + 0.31 * value], -1) * (1 - 0.6 * gap[..., None])
    return color, tone * 0.4 + fibers * 0.04 - gap * 3.2, 0.36 + 0.16 * (1 - tone) + 0.4 * gap


def wall(random):
    """Painted plaster, with the small bumps of a roller."""
    height = np.tanh(noise(random, 3.2)) * 0.5 + noise(random, 1.4) * 0.12 + noise(random, 40) * 0.25
    shade = 0.965 + 0.012 * noise(random, 60) + 0.008 * np.tanh(noise(random, 3.2))
    return np.repeat(shade[..., None], 3, -1), height * 0.35, 0.86 + 0.03 * noise(random, 12)


def cloth(random):
    """Threads that go over and under each other."""
    threads = 48
    x, y = COLUMNS * threads, ROWS * threads
    over = ((x.astype(int) + y.astype(int)) % 2).astype(float)
    round_x, round_y = np.sin(np.pi * (x % 1)), np.sin(np.pi * (y % 1))
    height = np.where(over > 0, round_y * (0.55 + 0.45 * round_x), round_x * (0.55 + 0.45 * round_y))
    fuzz = noise(random, 1.1)
    shade = 0.90 + 0.11 * height + 0.012 * fuzz + 0.012 * noise(random, 30)
    return np.repeat(shade[..., None], 3, -1), height * 1.1 + fuzz * 0.08, 0.93 - 0.05 * height


def normals(height):
    # Images go down and texture coordinates go up.
    right = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / 2
    up = (np.roll(height, 1, 0) - np.roll(height, -1, 0)) / 2
    vectors = np.stack([-right, -up, np.ones_like(height)], -1)
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)


def occlusion(height):
    """What is lower than its surroundings gets less light."""
    depth = sum(np.clip(blur(height, size) - height, 0, None) for size in (2, 6, 14)) / 3
    return np.clip(1 - 0.9 * depth, 0.3, 1)


def save(path, image, **options):
    Image.fromarray((np.clip(image, 0, 1) * 255 + 0.5).astype(np.uint8)).save(path, **options)


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for seed, finish in enumerate((wood, floor, wall, cloth)):
        color, height, roughness = finish(np.random.default_rng(seed))
        name = finish.__name__
        save(folder / f"{name}_color.jpg", color, quality=88)
        save(folder / f"{name}_normal.png", normals(height) * 0.5 + 0.5, optimize=True)
        save(folder / f"{name}_detail.jpg", np.stack([occlusion(height), roughness, np.zeros_like(height)], -1),
             quality=88, subsampling=0)


if __name__ == "__main__":
    main()
