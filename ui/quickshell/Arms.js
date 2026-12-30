.pragma library
.import "HairPhysics.js" as Vector

// Two-bone reach: turns a wrist position into the rotations of the arm.
// Vectors are in the scene. Results turn each bone from its rest pose in T.

// Maps a bone along `from` with its side `up` to the direction `to` with side `side`.
function frame(from, up, to, side) {
    const swing = Vector.between(from, to), now = Vector.rotate(swing, up)
    const flat = Vector.unit(Vector.add(side, Vector.scaled(to, -Vector.dot(side, to))))
    const angle = Math.atan2(Vector.dot(Vector.cross(now, flat), to), Vector.dot(now, flat))
    const s = Math.sin(angle / 2)
    return Vector.times([to[0] * s, to[1] * s, to[2] * s, Math.cos(angle / 2)], swing)
}

// sign: 1 for the left arm, which points to +X at rest, and -1 for the right one.
// Wrists bend 22 degrees at most.
const STIFF = Math.cos(22 * Math.PI / 180)
function limited(fingers, along) {
    let hand = Vector.unit(fingers)
    for (let i = 0; i < 12 && Vector.dot(hand, along) < STIFF; i++)
        hand = Vector.unit(Vector.add(hand, Vector.scaled(along, 0.25)))
    return hand
}

function reach(sign, shoulder, upper, fore, pose) {
    const span = Vector.add(pose.wrist, Vector.scaled(shoulder, -1)), axis = Vector.unit(span)
    const far = Math.min(Math.sqrt(Vector.dot(span, span)), (upper + fore) * 0.995)
    const reached = Math.max(far, Math.abs(upper - fore) + 0.03)
    const along = (upper * upper - fore * fore + reached * reached) / (2 * reached)
    const out = Vector.unit(Vector.add(pose.elbow, Vector.scaled(axis, -Vector.dot(pose.elbow, axis))))
    const elbow = Vector.add(Vector.scaled(axis, along),
                             Vector.scaled(out, Math.sqrt(Math.max(0, upper * upper - along * along))))
    const first = Vector.unit(elbow)
    const second = Vector.unit(Vector.add(Vector.scaled(axis, reached), Vector.scaled(elbow, -1)))
    // At rest the elbow folds to the front and the palms look down.
    const rest = [sign, 0, 0], hinge = Vector.unit(Vector.cross(first, second))
    const palm = Vector.unit(pose.palm)
    const flat = Vector.unit(Vector.add(palm, Vector.scaled(second, -Vector.dot(palm, second))))
    return {
        upper: frame(rest, [0, -sign, 0], first, hinge),
        // The forearm takes most of the twist of the hand, so the cuff follows it.
        fore: frame(rest, [0, -sign, 0], second, Vector.add(hinge, Vector.scaled(flat, 3 * sign))),
        hand: frame(rest, [0, -1, 0], limited(pose.fingers, second), palm)
    }
}
