.pragma library
// VRM spring bones: every joint keeps its inertia, returns to its rest pose and
// stays out of the spheres of the body. Quaternions are [x, y, z, w].

function add(a, b) { return [a[0] + b[0], a[1] + b[1], a[2] + b[2]] }
function scaled(a, k) { return [a[0] * k, a[1] * k, a[2] * k] }
function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]] }
function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] }
function unit(a) { return scaled(a, 1 / (Math.sqrt(dot(a, a)) || 1)) }
function times(a, b) {
    const v = add(add(scaled(b, a[3]), scaled(a, b[3])), cross(a, b))
    return [v[0], v[1], v[2], a[3] * b[3] - dot(a, b)]
}
function rotate(q, v) {
    const t = scaled(cross(q, v), 2)
    return add(add(v, scaled(t, q[3])), cross(q, t))
}
function inverse(q) { return [-q[0], -q[1], -q[2], q[3]] }
// The shortest turn between two unit vectors.
function between(a, b) {
    const w = 1 + dot(a, b)
    if (w < 1e-6) return [0, 0, 0, 1]
    const v = cross(a, b), k = 1 / Math.sqrt(dot(v, v) + w * w)
    return [v[0] * k, v[1] * k, v[2] * k, w * k]
}

// chains: [{parent, joints: [{node, position, rotation, tail, stiffness, drag, gravity, radius}]}]
// spheres: [{node, offset, radius}]; place(node) returns {position, rotation} in the scene.
function create(chains, spheres, place) {
    for (const chain of chains) {
        let {position, rotation} = place(chain.parent)
        for (const joint of chain.joints) {
            position = add(position, rotate(rotation, joint.position))
            rotation = times(rotation, joint.rotation)
            joint.length = Math.sqrt(dot(joint.tail, joint.tail))
            joint.now = joint.before = add(position, rotate(rotation, joint.tail))
        }
    }
    return {chains, spheres, place}
}

// turn(node, quaternion) receives the new local rotation of each joint.
function step(hair, seconds, turn) {
    const spheres = hair.spheres.map(sphere => {
        const {position, rotation} = hair.place(sphere.node)
        return {center: add(position, rotate(rotation, sphere.offset)), radius: sphere.radius}
    })
    for (const chain of hair.chains) {
        let {position, rotation} = hair.place(chain.parent)
        for (const joint of chain.joints) {
            position = add(position, rotate(rotation, joint.position))
            const rest = times(rotation, joint.rotation), axis = unit(rotate(rest, joint.tail))
            const onLength = point => add(position, scaled(unit(add(point, scaled(position, -1))), joint.length))
            let next = add(joint.now, scaled(add(joint.now, scaled(joint.before, -1)), 1 - joint.drag))
            next = add(next, scaled(axis, joint.stiffness * seconds))
            next = onLength(add(next, scaled(joint.gravity, seconds)))
            for (const sphere of spheres) {
                const away = add(next, scaled(sphere.center, -1)), reach = sphere.radius + joint.radius
                if (dot(away, away) < reach * reach) next = onLength(add(sphere.center, scaled(unit(away), reach)))
            }
            joint.before = joint.now
            joint.now = next
            const turned = times(between(axis, unit(add(next, scaled(position, -1)))), rest)
            turn(joint.node, times(inverse(rotation), turned))
            rotation = turned
        }
    }
}
