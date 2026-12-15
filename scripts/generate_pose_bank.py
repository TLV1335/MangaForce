#!/usr/bin/env python3
"""
Generate 30 standard OpenPose COCO-18 skeleton PNGs and pose_bank/pose_index.json.

Uses only Python stdlib + Pillow (PIL.Image, PIL.ImageDraw) for zero extra dependencies.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]

Aspect = Literal["square", "wide", "portrait"]
Category = Literal["dialogue", "action", "intimate"]
Facing = Literal["front", "left", "right", "back", "3q_left", "3q_right"]
Point = tuple[float, float]
Skeleton = list[Point | None]

ASPECT_DIMS: dict[Aspect, tuple[int, int]] = {
    "square": (1024, 1024),
    "wide": (1152, 896),
    "portrait": (896, 1152),
}

# Standard OpenPose COCO-18 keypoint order:
# 0=Nose, 1=Neck, 2=RShoulder, 3=RElbow, 4=RWrist, 5=LShoulder, 6=LElbow, 7=LWrist,
# 8=RHip, 9=RKnee, 10=RAnkle, 11=LHip, 12=LKnee, 13=LAnkle, 14=REye, 15=LEye, 16=REar, 17=LEar
COCO18_KEYPOINTS: tuple[str, ...] = (
    "Nose",
    "Neck",
    "RShoulder",
    "RElbow",
    "RWrist",
    "LShoulder",
    "LElbow",
    "LWrist",
    "RHip",
    "RKnee",
    "RAnkle",
    "LHip",
    "LKnee",
    "LAnkle",
    "REye",
    "LEye",
    "REar",
    "LEar",
)

LIMB_PAIRS: tuple[tuple[int, int], ...] = (
    (1, 2),
    (1, 5),
    (2, 3),
    (3, 4),
    (5, 6),
    (6, 7),
    (1, 8),
    (8, 9),
    (9, 10),
    (1, 11),
    (11, 12),
    (12, 13),
    (1, 0),
    (0, 14),
    (14, 16),
    (0, 15),
    (15, 17),
)

OPENPOSE_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 0, 0),
    (255, 85, 0),
    (255, 170, 0),
    (255, 255, 0),
    (170, 255, 0),
    (85, 255, 0),
    (0, 255, 0),
    (0, 255, 85),
    (0, 255, 170),
    (0, 255, 255),
    (0, 170, 255),
    (0, 85, 255),
    (0, 0, 255),
    (85, 0, 255),
    (170, 0, 255),
    (255, 0, 255),
    (255, 0, 170),
    (255, 0, 85),
)


@dataclass(frozen=True)
class PoseSpec:
    pose_id: str
    category: Category
    aspect: Aspect
    description: str
    skeletons: tuple[Skeleton, ...]

    @property
    def subjects(self) -> int:
        return len(self.skeletons)

    @property
    def dimensions(self) -> tuple[int, int]:
        return ASPECT_DIMS[self.aspect]


def _head_points(
    neck: Point,
    nose: Point | None,
    facing: Facing,
    scale: float,
) -> tuple[Point | None, Point | None, Point | None, Point | None, Point | None]:
    """Compute Nose, REye, LEye, REar, LEar in normalized coordinates."""
    if facing == "back" or nose is None:
        rear = (neck[0] + 0.028 * scale, neck[1] - 0.068 * scale)
        lear = (neck[0] - 0.028 * scale, neck[1] - 0.068 * scale)
        return None, None, None, rear, lear

    nx, ny = nose
    if facing == "front":
        return (
            nose,
            (nx - 0.016 * scale, ny - 0.014 * scale),
            (nx + 0.016 * scale, ny - 0.014 * scale),
            (nx - 0.036 * scale, ny - 0.004 * scale),
            (nx + 0.036 * scale, ny - 0.004 * scale),
        )
    if facing == "3q_left":
        return (
            nose,
            (nx - 0.009 * scale, ny - 0.014 * scale),
            (nx + 0.020 * scale, ny - 0.014 * scale),
            None,
            (nx + 0.042 * scale, ny - 0.004 * scale),
        )
    if facing == "3q_right":
        return (
            nose,
            (nx - 0.020 * scale, ny - 0.014 * scale),
            (nx + 0.009 * scale, ny - 0.014 * scale),
            (nx - 0.042 * scale, ny - 0.004 * scale),
            None,
        )
    if facing == "left":
        return (
            nose,
            None,
            (nx + 0.016 * scale, ny - 0.014 * scale),
            None,
            (nx + 0.040 * scale, ny - 0.004 * scale),
        )
    # facing == "right"
    return (
        nose,
        (nx - 0.016 * scale, ny - 0.014 * scale),
        None,
        (nx - 0.040 * scale, ny - 0.004 * scale),
        None,
    )


def make_skeleton(
    *,
    neck: Point,
    nose: Point | None = None,
    facing: Facing = "front",
    head_scale: float = 1.0,
    r_arm: tuple[Point | None, Point | None, Point | None] = (None, None, None),
    l_arm: tuple[Point | None, Point | None, Point | None] = (None, None, None),
    r_leg: tuple[Point | None, Point | None, Point | None] = (None, None, None),
    l_leg: tuple[Point | None, Point | None, Point | None] = (None, None, None),
) -> Skeleton:
    """Build an 18-keypoint COCO-18 skeleton from anatomical limb chains."""
    n, reye, leye, rear, lear = _head_points(neck, nose, facing, head_scale)
    return [
        n,
        neck,
        r_arm[0],
        r_arm[1],
        r_arm[2],
        l_arm[0],
        l_arm[1],
        l_arm[2],
        r_leg[0],
        r_leg[1],
        r_leg[2],
        l_leg[0],
        l_leg[1],
        l_leg[2],
        reye,
        leye,
        rear,
        lear,
    ]


def build_pose_catalog() -> list[PoseSpec]:
    """Return the canonical 30 poses (10 dialogue, 10 action, 10 intimate)."""
    poses: list[PoseSpec] = [
        # --- DIALOGUE (10) ---
        PoseSpec(
            pose_id="dialogue_stand_front",
            category="dialogue",
            aspect="portrait",
            description="Single character standing upright facing camera in casual conversation.",
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.21),
                    nose=(0.50, 0.14),
                    facing="front",
                    r_arm=((0.40, 0.23), (0.37, 0.37), (0.38, 0.50)),
                    l_arm=((0.60, 0.23), (0.63, 0.37), (0.62, 0.50)),
                    r_leg=((0.44, 0.49), (0.43, 0.70), (0.43, 0.90)),
                    l_leg=((0.56, 0.49), (0.57, 0.70), (0.57, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_closeup_portrait",
            category="dialogue",
            aspect="square",
            description="Bust close-up portrait angled slightly 3/4 for emotional dialogue.",
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.56),
                    nose=(0.47, 0.35),
                    facing="3q_left",
                    head_scale=1.9,
                    r_arm=((0.28, 0.62), (0.22, 0.88), None),
                    l_arm=((0.72, 0.62), (0.78, 0.88), None),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_sit_table",
            category="dialogue",
            aspect="square",
            description="Character seated at a table leaning slightly forward with hands resting.",
            skeletons=(
                make_skeleton(
                    neck=(0.56, 0.29),
                    nose=(0.52, 0.20),
                    facing="3q_left",
                    r_arm=((0.47, 0.32), (0.41, 0.47), (0.31, 0.52)),
                    l_arm=((0.65, 0.32), (0.58, 0.49), (0.45, 0.53)),
                    r_leg=((0.53, 0.58), (0.39, 0.63), (0.38, 0.86)),
                    l_leg=((0.62, 0.58), (0.47, 0.65), (0.46, 0.88)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_turn_back",
            category="dialogue",
            aspect="portrait",
            description="Character standing with back turned to viewer, glancing slightly aside.",
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.21),
                    facing="back",
                    r_arm=((0.60, 0.23), (0.63, 0.37), (0.61, 0.50)),
                    l_arm=((0.40, 0.23), (0.37, 0.37), (0.39, 0.50)),
                    r_leg=((0.56, 0.49), (0.57, 0.70), (0.56, 0.90)),
                    l_leg=((0.44, 0.49), (0.43, 0.70), (0.44, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_two_facing",
            category="dialogue",
            aspect="wide",
            description="Two characters standing face-to-face in conversation, one gesturing.",
            skeletons=(
                make_skeleton(
                    neck=(0.28, 0.24),
                    nose=(0.31, 0.16),
                    facing="right",
                    r_arm=((0.24, 0.27), (0.29, 0.41), (0.38, 0.36)),
                    l_arm=((0.31, 0.27), (0.33, 0.42), (0.34, 0.54)),
                    r_leg=((0.26, 0.54), (0.26, 0.73), (0.25, 0.91)),
                    l_leg=((0.31, 0.54), (0.32, 0.73), (0.33, 0.91)),
                ),
                make_skeleton(
                    neck=(0.72, 0.24),
                    nose=(0.69, 0.16),
                    facing="left",
                    r_arm=((0.69, 0.27), (0.67, 0.42), (0.66, 0.54)),
                    l_arm=((0.76, 0.27), (0.74, 0.42), (0.70, 0.52)),
                    r_leg=((0.69, 0.54), (0.68, 0.73), (0.67, 0.91)),
                    l_leg=((0.74, 0.54), (0.74, 0.73), (0.75, 0.91)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_over_shoulder",
            category="dialogue",
            aspect="wide",
            description="Over-the-shoulder shot: foreground listener back on left, speaker facing.",
            skeletons=(
                make_skeleton(
                    neck=(0.24, 0.45),
                    facing="back",
                    head_scale=1.6,
                    r_arm=((0.37, 0.50), (0.41, 0.74), (0.42, 0.92)),
                    l_arm=((0.12, 0.50), (0.10, 0.74), (0.11, 0.92)),
                ),
                make_skeleton(
                    neck=(0.68, 0.27),
                    nose=(0.66, 0.19),
                    facing="3q_left",
                    head_scale=0.95,
                    r_arm=((0.60, 0.30), (0.58, 0.44), (0.54, 0.49)),
                    l_arm=((0.76, 0.30), (0.79, 0.45), (0.77, 0.58)),
                    r_leg=((0.64, 0.56), (0.63, 0.74), (0.63, 0.90)),
                    l_leg=((0.72, 0.56), (0.73, 0.74), (0.73, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_walk_side",
            category="dialogue",
            aspect="portrait",
            description="Side profile relaxed walking stride moving to the right.",
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.21),
                    nose=(0.54, 0.14),
                    facing="right",
                    r_arm=((0.47, 0.24), (0.42, 0.37), (0.39, 0.49)),
                    l_arm=((0.53, 0.24), (0.57, 0.36), (0.62, 0.46)),
                    r_leg=((0.48, 0.50), (0.56, 0.69), (0.61, 0.89)),
                    l_leg=((0.51, 0.50), (0.43, 0.70), (0.37, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_lean_railing",
            category="dialogue",
            aspect="square",
            description="Character leaning casually on a railing with bent elbows.",
            skeletons=(
                make_skeleton(
                    neck=(0.48, 0.25),
                    nose=(0.46, 0.17),
                    facing="3q_left",
                    r_arm=((0.39, 0.28), (0.32, 0.41), (0.39, 0.46)),
                    l_arm=((0.57, 0.28), (0.52, 0.43), (0.43, 0.46)),
                    r_leg=((0.45, 0.52), (0.48, 0.71), (0.53, 0.90)),
                    l_leg=((0.55, 0.52), (0.52, 0.71), (0.45, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_arms_crossed",
            category="dialogue",
            aspect="portrait",
            description="Confident standing pose with arms folded across chest.",
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.21),
                    nose=(0.49, 0.14),
                    facing="3q_left",
                    r_arm=((0.40, 0.24), (0.36, 0.36), (0.56, 0.36)),
                    l_arm=((0.60, 0.24), (0.64, 0.36), (0.43, 0.34)),
                    r_leg=((0.44, 0.50), (0.43, 0.70), (0.41, 0.90)),
                    l_leg=((0.56, 0.50), (0.58, 0.70), (0.60, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="dialogue_whisper_ear",
            category="dialogue",
            aspect="square",
            description=(
                "Two characters close bust-up: one leaning in to whisper in the other's ear."
            ),
            skeletons=(
                make_skeleton(
                    neck=(0.35, 0.45),
                    nose=(0.42, 0.33),
                    facing="right",
                    head_scale=1.25,
                    r_arm=((0.27, 0.48), (0.29, 0.68), (0.38, 0.56)),
                    l_arm=((0.40, 0.48), (0.47, 0.63), (0.46, 0.40)),
                    r_leg=((0.30, 0.80), None, None),
                    l_leg=((0.39, 0.80), None, None),
                ),
                make_skeleton(
                    neck=(0.64, 0.44),
                    nose=(0.61, 0.32),
                    facing="3q_left",
                    head_scale=1.25,
                    r_arm=((0.55, 0.48), (0.53, 0.68), (0.56, 0.82)),
                    l_arm=((0.74, 0.48), (0.76, 0.68), (0.74, 0.84)),
                    r_leg=((0.58, 0.80), None, None),
                    l_leg=((0.70, 0.80), None, None),
                ),
            ),
        ),
        # --- ACTION (10) ---
        PoseSpec(
            pose_id="action_punch_forward",
            category="action",
            aspect="square",
            description="Dynamic forward lunge throwing a straight punch toward upper right.",
            skeletons=(
                make_skeleton(
                    neck=(0.46, 0.28),
                    nose=(0.50, 0.21),
                    facing="3q_right",
                    r_arm=((0.40, 0.32), (0.32, 0.44), (0.27, 0.38)),
                    l_arm=((0.54, 0.28), (0.68, 0.28), (0.83, 0.27)),
                    r_leg=((0.40, 0.54), (0.29, 0.72), (0.18, 0.89)),
                    l_leg=((0.52, 0.54), (0.65, 0.69), (0.71, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_sword_slash",
            category="action",
            aspect="wide",
            description="Wide two-handed sword slash sweeping diagonally across body.",
            skeletons=(
                make_skeleton(
                    neck=(0.48, 0.27),
                    nose=(0.51, 0.19),
                    facing="3q_right",
                    r_arm=((0.41, 0.29), (0.55, 0.34), (0.68, 0.40)),
                    l_arm=((0.56, 0.29), (0.64, 0.35), (0.70, 0.41)),
                    r_leg=((0.41, 0.55), (0.30, 0.73), (0.20, 0.89)),
                    l_leg=((0.54, 0.55), (0.67, 0.70), (0.76, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_dodge_lean",
            category="action",
            aspect="square",
            description="Sharp backwards/sideways evade lean dodging an incoming strike.",
            skeletons=(
                make_skeleton(
                    neck=(0.36, 0.38),
                    nose=(0.34, 0.29),
                    facing="3q_right",
                    r_arm=((0.28, 0.42), (0.20, 0.55), (0.17, 0.67)),
                    l_arm=((0.45, 0.36), (0.56, 0.31), (0.67, 0.26)),
                    r_leg=((0.46, 0.61), (0.36, 0.76), (0.29, 0.90)),
                    l_leg=((0.57, 0.60), (0.68, 0.74), (0.76, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_sprint_dash",
            category="action",
            aspect="wide",
            description="High-speed low forward sprint dashing to the right.",
            skeletons=(
                make_skeleton(
                    neck=(0.58, 0.30),
                    nose=(0.64, 0.24),
                    facing="right",
                    r_arm=((0.53, 0.31), (0.41, 0.36), (0.31, 0.31)),
                    l_arm=((0.61, 0.33), (0.68, 0.44), (0.77, 0.39)),
                    r_leg=((0.44, 0.53), (0.58, 0.62), (0.55, 0.82)),
                    l_leg=((0.40, 0.54), (0.26, 0.69), (0.14, 0.84)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_jump_kick",
            category="action",
            aspect="portrait",
            description="Airborne flying kick with lead leg extended high and rear knee tucked.",
            skeletons=(
                make_skeleton(
                    neck=(0.40, 0.30),
                    nose=(0.44, 0.22),
                    facing="3q_right",
                    r_arm=((0.31, 0.30), (0.21, 0.25), (0.14, 0.20)),
                    l_arm=((0.48, 0.32), (0.57, 0.40), (0.65, 0.36)),
                    r_leg=((0.41, 0.53), (0.31, 0.64), (0.22, 0.58)),
                    l_leg=((0.49, 0.53), (0.66, 0.49), (0.84, 0.42)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_guard_block",
            category="action",
            aspect="square",
            description="Low braced defensive guard with forearms shielding face and chest.",
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.30),
                    nose=(0.52, 0.23),
                    facing="3q_right",
                    r_arm=((0.40, 0.33), (0.45, 0.43), (0.54, 0.26)),
                    l_arm=((0.60, 0.33), (0.64, 0.41), (0.58, 0.23)),
                    r_leg=((0.42, 0.56), (0.34, 0.72), (0.29, 0.89)),
                    l_leg=((0.56, 0.56), (0.65, 0.72), (0.71, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_clash_two",
            category="action",
            aspect="wide",
            description="Two combatants clashing center-frame in close-quarters combat.",
            skeletons=(
                make_skeleton(
                    neck=(0.35, 0.28),
                    nose=(0.39, 0.21),
                    facing="right",
                    r_arm=((0.30, 0.30), (0.39, 0.35), (0.50, 0.28)),
                    l_arm=((0.38, 0.30), (0.45, 0.38), (0.52, 0.32)),
                    r_leg=((0.28, 0.54), (0.20, 0.72), (0.13, 0.89)),
                    l_leg=((0.36, 0.54), (0.44, 0.70), (0.48, 0.89)),
                ),
                make_skeleton(
                    neck=(0.66, 0.30),
                    nose=(0.62, 0.22),
                    facing="left",
                    r_arm=((0.62, 0.32), (0.56, 0.40), (0.51, 0.29)),
                    l_arm=((0.72, 0.32), (0.64, 0.42), (0.54, 0.35)),
                    r_leg=((0.62, 0.55), (0.54, 0.71), (0.51, 0.89)),
                    l_leg=((0.71, 0.55), (0.80, 0.72), (0.87, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_low_crouch_ready",
            category="action",
            aspect="square",
            description="Deep crouched predatory ready stance with one hand touching the ground.",
            skeletons=(
                make_skeleton(
                    neck=(0.52, 0.46),
                    nose=(0.56, 0.38),
                    facing="3q_right",
                    r_arm=((0.44, 0.48), (0.34, 0.54), (0.24, 0.50)),
                    l_arm=((0.59, 0.49), (0.63, 0.67), (0.66, 0.84)),
                    r_leg=((0.42, 0.64), (0.31, 0.76), (0.24, 0.89)),
                    l_leg=((0.54, 0.65), (0.64, 0.72), (0.60, 0.89)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_cast_energy",
            category="action",
            aspect="portrait",
            description=(
                "Dramatic energy/spell release with both arms thrust forward and wide stance."
            ),
            skeletons=(
                make_skeleton(
                    neck=(0.50, 0.27),
                    nose=(0.50, 0.19),
                    facing="front",
                    r_arm=((0.39, 0.29), (0.28, 0.24), (0.19, 0.17)),
                    l_arm=((0.61, 0.29), (0.72, 0.24), (0.81, 0.17)),
                    r_leg=((0.43, 0.53), (0.37, 0.71), (0.32, 0.90)),
                    l_leg=((0.57, 0.53), (0.63, 0.71), (0.68, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="action_back_to_back",
            category="action",
            aspect="square",
            description="Two allies standing back-to-back in combat readiness facing outward.",
            skeletons=(
                make_skeleton(
                    neck=(0.39, 0.25),
                    nose=(0.35, 0.18),
                    facing="left",
                    r_arm=((0.36, 0.28), (0.27, 0.39), (0.18, 0.36)),
                    l_arm=((0.43, 0.28), (0.40, 0.42), (0.33, 0.48)),
                    r_leg=((0.36, 0.53), (0.28, 0.71), (0.22, 0.90)),
                    l_leg=((0.44, 0.53), (0.45, 0.71), (0.44, 0.90)),
                ),
                make_skeleton(
                    neck=(0.61, 0.25),
                    nose=(0.65, 0.18),
                    facing="right",
                    r_arm=((0.57, 0.28), (0.60, 0.42), (0.67, 0.48)),
                    l_arm=((0.64, 0.28), (0.73, 0.39), (0.82, 0.36)),
                    r_leg=((0.56, 0.53), (0.55, 0.71), (0.56, 0.90)),
                    l_leg=((0.64, 0.53), (0.72, 0.71), (0.78, 0.90)),
                ),
            ),
        ),
        # --- INTIMATE (10) ---
        PoseSpec(
            pose_id="intimate_hug_front",
            category="intimate",
            aspect="portrait",
            description="Two figures standing in a tight face-to-face embrace.",
            skeletons=(
                make_skeleton(
                    neck=(0.43, 0.22),
                    nose=(0.46, 0.15),
                    facing="right",
                    r_arm=((0.38, 0.25), (0.45, 0.36), (0.57, 0.34)),
                    l_arm=((0.47, 0.25), (0.55, 0.28), (0.60, 0.24)),
                    r_leg=((0.40, 0.50), (0.40, 0.70), (0.39, 0.90)),
                    l_leg=((0.47, 0.50), (0.48, 0.70), (0.48, 0.90)),
                ),
                make_skeleton(
                    neck=(0.57, 0.25),
                    nose=(0.54, 0.18),
                    facing="left",
                    head_scale=0.95,
                    r_arm=((0.53, 0.28), (0.46, 0.26), (0.41, 0.22)),
                    l_arm=((0.62, 0.28), (0.54, 0.40), (0.42, 0.39)),
                    r_leg=((0.52, 0.52), (0.52, 0.71), (0.52, 0.90)),
                    l_leg=((0.60, 0.52), (0.60, 0.71), (0.61, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_wall_pin",
            category="intimate",
            aspect="portrait",
            description="Wall pin (kabedon): taller figure leaning in with hand braced on wall.",
            skeletons=(
                make_skeleton(
                    neck=(0.38, 0.22),
                    nose=(0.42, 0.15),
                    facing="right",
                    r_arm=((0.33, 0.25), (0.35, 0.40), (0.41, 0.51)),
                    l_arm=((0.43, 0.25), (0.55, 0.22), (0.69, 0.19)),
                    r_leg=((0.35, 0.50), (0.35, 0.70), (0.34, 0.90)),
                    l_leg=((0.42, 0.50), (0.47, 0.70), (0.48, 0.90)),
                ),
                make_skeleton(
                    neck=(0.64, 0.27),
                    nose=(0.60, 0.20),
                    facing="left",
                    head_scale=0.95,
                    r_arm=((0.60, 0.30), (0.54, 0.41), (0.48, 0.35)),
                    l_arm=((0.69, 0.30), (0.71, 0.44), (0.69, 0.55)),
                    r_leg=((0.61, 0.53), (0.61, 0.72), (0.61, 0.90)),
                    l_leg=((0.68, 0.53), (0.68, 0.72), (0.69, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_hold_hands",
            category="intimate",
            aspect="wide",
            description="Two figures standing side-by-side holding hands in the center.",
            skeletons=(
                make_skeleton(
                    neck=(0.36, 0.24),
                    nose=(0.38, 0.16),
                    facing="3q_right",
                    r_arm=((0.28, 0.27), (0.26, 0.42), (0.27, 0.55)),
                    l_arm=((0.44, 0.27), (0.47, 0.41), (0.50, 0.53)),
                    r_leg=((0.32, 0.53), (0.31, 0.72), (0.31, 0.90)),
                    l_leg=((0.40, 0.53), (0.41, 0.72), (0.41, 0.90)),
                ),
                make_skeleton(
                    neck=(0.64, 0.26),
                    nose=(0.62, 0.18),
                    facing="3q_left",
                    head_scale=0.95,
                    r_arm=((0.56, 0.29), (0.53, 0.42), (0.50, 0.53)),
                    l_arm=((0.72, 0.29), (0.74, 0.43), (0.73, 0.56)),
                    r_leg=((0.60, 0.54), (0.59, 0.72), (0.59, 0.90)),
                    l_leg=((0.68, 0.54), (0.69, 0.72), (0.69, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_carry_princess",
            category="intimate",
            aspect="wide",
            description="Princess carry: standing figure cradling second figure horizontally.",
            skeletons=(
                make_skeleton(
                    neck=(0.45, 0.22),
                    nose=(0.47, 0.14),
                    facing="3q_right",
                    r_arm=((0.38, 0.25), (0.37, 0.41), (0.41, 0.49)),
                    l_arm=((0.52, 0.25), (0.57, 0.39), (0.57, 0.49)),
                    r_leg=((0.41, 0.52), (0.40, 0.71), (0.39, 0.90)),
                    l_leg=((0.49, 0.52), (0.50, 0.71), (0.51, 0.90)),
                ),
                make_skeleton(
                    neck=(0.35, 0.42),
                    nose=(0.38, 0.34),
                    facing="3q_right",
                    head_scale=0.95,
                    r_arm=((0.32, 0.46), (0.39, 0.34), (0.44, 0.25)),
                    l_arm=((0.38, 0.45), (0.44, 0.32), (0.47, 0.24)),
                    r_leg=((0.55, 0.49), (0.68, 0.54), (0.75, 0.63)),
                    l_leg=((0.56, 0.46), (0.69, 0.48), (0.77, 0.55)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_lap_sit",
            category="intimate",
            aspect="portrait",
            description="One figure seated upright while second figure sits closely on their lap.",
            skeletons=(
                make_skeleton(
                    neck=(0.45, 0.31),
                    nose=(0.47, 0.23),
                    facing="3q_right",
                    r_arm=((0.36, 0.34), (0.36, 0.48), (0.45, 0.50)),
                    l_arm=((0.54, 0.34), (0.58, 0.47), (0.52, 0.52)),
                    r_leg=((0.40, 0.58), (0.44, 0.69), (0.42, 0.89)),
                    l_leg=((0.50, 0.58), (0.58, 0.68), (0.57, 0.89)),
                ),
                make_skeleton(
                    neck=(0.54, 0.35),
                    nose=(0.51, 0.27),
                    facing="left",
                    head_scale=0.95,
                    r_arm=((0.50, 0.38), (0.46, 0.31), (0.44, 0.28)),
                    l_arm=((0.58, 0.38), (0.52, 0.30), (0.46, 0.28)),
                    r_leg=((0.52, 0.57), (0.41, 0.62), (0.36, 0.78)),
                    l_leg=((0.57, 0.57), (0.46, 0.64), (0.41, 0.80)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_back_hug",
            category="intimate",
            aspect="portrait",
            description="Rear figure hugging front figure from behind with arms wrapped at waist.",
            skeletons=(
                make_skeleton(
                    neck=(0.47, 0.25),
                    nose=(0.45, 0.18),
                    facing="3q_left",
                    head_scale=0.95,
                    r_arm=((0.39, 0.28), (0.38, 0.41), (0.45, 0.44)),
                    l_arm=((0.55, 0.28), (0.56, 0.41), (0.49, 0.45)),
                    r_leg=((0.42, 0.53), (0.42, 0.72), (0.41, 0.90)),
                    l_leg=((0.51, 0.53), (0.52, 0.72), (0.52, 0.90)),
                ),
                make_skeleton(
                    neck=(0.55, 0.22),
                    nose=(0.52, 0.15),
                    facing="3q_left",
                    r_arm=((0.47, 0.25), (0.40, 0.37), (0.48, 0.42)),
                    l_arm=((0.63, 0.25), (0.61, 0.39), (0.49, 0.44)),
                    r_leg=((0.51, 0.51), (0.51, 0.71), (0.50, 0.90)),
                    l_leg=((0.59, 0.51), (0.60, 0.71), (0.60, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_bed_lean_over",
            category="intimate",
            aspect="wide",
            description="One figure reclining horizontally while partner leans closely over them.",
            skeletons=(
                make_skeleton(
                    neck=(0.30, 0.67),
                    nose=(0.28, 0.60),
                    facing="front",
                    r_arm=((0.28, 0.61), (0.21, 0.55), (0.16, 0.63)),
                    l_arm=((0.33, 0.73), (0.39, 0.66), (0.41, 0.55)),
                    r_leg=((0.54, 0.68), (0.71, 0.69), (0.87, 0.71)),
                    l_leg=((0.55, 0.75), (0.72, 0.76), (0.88, 0.78)),
                ),
                make_skeleton(
                    neck=(0.46, 0.38),
                    nose=(0.39, 0.41),
                    facing="left",
                    r_arm=((0.43, 0.37), (0.37, 0.50), (0.36, 0.63)),
                    l_arm=((0.49, 0.43), (0.47, 0.57), (0.47, 0.68)),
                    r_leg=((0.62, 0.51), (0.75, 0.60), (0.88, 0.58)),
                    l_leg=((0.64, 0.57), (0.77, 0.66), (0.90, 0.64)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_embrace_kneel",
            category="intimate",
            aspect="square",
            description="Two figures kneeling close together in a mutual embrace.",
            skeletons=(
                make_skeleton(
                    neck=(0.41, 0.34),
                    nose=(0.45, 0.26),
                    facing="right",
                    r_arm=((0.35, 0.37), (0.43, 0.48), (0.55, 0.45)),
                    l_arm=((0.46, 0.37), (0.54, 0.39), (0.59, 0.35)),
                    r_leg=((0.38, 0.60), (0.42, 0.78), (0.31, 0.85)),
                    l_leg=((0.46, 0.60), (0.50, 0.78), (0.38, 0.86)),
                ),
                make_skeleton(
                    neck=(0.59, 0.36),
                    nose=(0.55, 0.28),
                    facing="left",
                    head_scale=0.95,
                    r_arm=((0.54, 0.39), (0.46, 0.37), (0.41, 0.33)),
                    l_arm=((0.65, 0.39), (0.57, 0.50), (0.45, 0.49)),
                    r_leg=((0.54, 0.61), (0.51, 0.78), (0.62, 0.86)),
                    l_leg=((0.62, 0.61), (0.59, 0.78), (0.70, 0.85)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_side_lie_close",
            category="intimate",
            aspect="wide",
            description="Top-down view of two figures lying on their sides facing closely.",
            skeletons=(
                make_skeleton(
                    neck=(0.38, 0.38),
                    nose=(0.42, 0.32),
                    facing="right",
                    r_arm=((0.33, 0.41), (0.28, 0.49), (0.34, 0.53)),
                    l_arm=((0.43, 0.39), (0.51, 0.41), (0.57, 0.38)),
                    r_leg=((0.34, 0.64), (0.32, 0.78), (0.29, 0.90)),
                    l_leg=((0.42, 0.64), (0.44, 0.78), (0.40, 0.90)),
                ),
                make_skeleton(
                    neck=(0.62, 0.40),
                    nose=(0.58, 0.34),
                    facing="left",
                    head_scale=0.95,
                    r_arm=((0.57, 0.41), (0.49, 0.43), (0.43, 0.40)),
                    l_arm=((0.67, 0.43), (0.71, 0.51), (0.65, 0.55)),
                    r_leg=((0.58, 0.65), (0.56, 0.79), (0.60, 0.90)),
                    l_leg=((0.66, 0.65), (0.68, 0.79), (0.71, 0.90)),
                ),
            ),
        ),
        PoseSpec(
            pose_id="intimate_chin_lift",
            category="intimate",
            aspect="square",
            description="Close upper-body pose with one figure gently lifting the other's chin.",
            skeletons=(
                make_skeleton(
                    neck=(0.35, 0.42),
                    nose=(0.39, 0.30),
                    facing="right",
                    head_scale=1.25,
                    r_arm=((0.26, 0.46), (0.25, 0.66), (0.28, 0.84)),
                    l_arm=((0.42, 0.45), (0.50, 0.48), (0.58, 0.37)),
                    r_leg=((0.30, 0.80), None, None),
                    l_leg=((0.39, 0.80), None, None),
                ),
                make_skeleton(
                    neck=(0.66, 0.44),
                    nose=(0.61, 0.32),
                    facing="left",
                    head_scale=1.2,
                    r_arm=((0.58, 0.48), (0.54, 0.66), (0.52, 0.50)),
                    l_arm=((0.74, 0.48), (0.76, 0.68), (0.74, 0.84)),
                    r_leg=((0.61, 0.82), None, None),
                    l_leg=((0.71, 0.82), None, None),
                ),
            ),
        ),
    ]
    return poses


def _draw_limb_ellipse(
    draw: ImageDraw.ImageDraw,
    p1: Point,
    p2: Point,
    stick_width: float,
    color: tuple[int, int, int],
) -> None:
    """Draw an OpenPose-style filled rotated ellipse between two pixel points."""
    x1, y1 = p1
    x2, y2 = p2
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 1.0:
        return

    mx = (x1 + x2) / 2.0
    my = (y1 + y2) / 2.0
    half_len = length / 2.0
    angle = math.atan2(dy, dx)
    cos_a = math.cos(angle)
    sin_a = math.sin(angle)

    steps = 20
    poly: list[tuple[float, float]] = []
    for i in range(steps):
        theta = (2.0 * math.pi * i) / steps
        lx = half_len * math.cos(theta)
        ly = stick_width * math.sin(theta)
        rx = mx + lx * cos_a - ly * sin_a
        ry = my + lx * sin_a + ly * cos_a
        poly.append((rx, ry))

    draw.polygon(poly, fill=color)


def render_pose_image(spec: PoseSpec) -> Image.Image:
    """Render a PoseSpec onto a pure black RGB OpenPose COCO-18 canvas."""
    width, height = spec.dimensions
    img = Image.new("RGB", (width, height), (0, 0, 0))
    draw = ImageDraw.Draw(img)

    min_dim = min(width, height)
    stick_width = max(4.0, min_dim * 0.0065)
    joint_radius = max(5.0, min_dim * 0.008)

    for skeleton in spec.skeletons:
        pixels: list[Point | None] = [
            (pt[0] * width, pt[1] * height) if pt is not None else None for pt in skeleton
        ]

        for idx, (a, b) in enumerate(LIMB_PAIRS):
            pa = pixels[a]
            pb = pixels[b]
            if pa is None or pb is None:
                continue
            r, g, b_col = OPENPOSE_COLORS[idx]
            limb_color = (int(r * 0.6), int(g * 0.6), int(b_col * 0.6))
            _draw_limb_ellipse(draw, pa, pb, stick_width, limb_color)

        for k_idx, pt in enumerate(pixels):
            if pt is None:
                continue
            px, py = pt
            draw.ellipse(
                (px - joint_radius, py - joint_radius, px + joint_radius, py + joint_radius),
                fill=OPENPOSE_COLORS[k_idx],
            )

    return img


def build_pose_index(poses: list[PoseSpec]) -> dict[str, object]:
    """Build the JSON-serializable pose_index.json payload."""
    return {
        "version": "1.0",
        "count": len(poses),
        "poses": [
            {
                "pose_id": p.pose_id,
                "file": f"{p.pose_id}.png",
                "category": p.category,
                "subjects": p.subjects,
                "aspect": p.aspect,
                "width": p.dimensions[0],
                "height": p.dimensions[1],
                "description": p.description,
            }
            for p in poses
        ],
    }


def generate_pose_bank(
    out_dir: Path,
    *,
    overwrite: bool = False,
    dry_run: bool = False,
) -> list[Path]:
    """Generate all 30 OpenPose PNGs and pose_index.json in out_dir."""
    poses = build_pose_catalog()
    written: list[Path] = []

    if not dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)

    for spec in poses:
        png_path = out_dir / f"{spec.pose_id}.png"
        if dry_run:
            w, h = spec.dimensions
            print(f"[DRY-RUN] {png_path} ({w}x{h}, {spec.category}, subjects={spec.subjects})")
            written.append(png_path)
            continue

        if png_path.exists() and not overwrite:
            continue

        img = render_pose_image(spec)
        img.save(png_path, format="PNG")
        written.append(png_path)

    index_path = out_dir / "pose_index.json"
    if dry_run:
        print(f"[DRY-RUN] {index_path} (count={len(poses)})")
        written.append(index_path)
    elif overwrite or not index_path.exists():
        index_payload = build_pose_index(poses)
        index_path.write_text(
            json.dumps(index_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        written.append(index_path)

    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate 30 OpenPose COCO-18 pose PNGs and pose_index.json."
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "pose_bank",
        help="Output directory for pose PNGs and pose_index.json (default: pose_bank)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing pose PNGs and pose_index.json",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned outputs without writing files",
    )
    args = parser.parse_args()

    out_dir = args.out_dir if args.out_dir.is_absolute() else (Path.cwd() / args.out_dir)
    written = generate_pose_bank(out_dir, overwrite=args.overwrite, dry_run=args.dry_run)
    action = "Planned" if args.dry_run else "Generated"
    print(f"{action} {len(written)} artifact(s) in {out_dir}")


if __name__ == "__main__":
    main()
