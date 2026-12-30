// A classroom built in code: wood floor, board, windows, shelves and desks.
// Each enrolled student has a seat, marked with their own photo and a ring in the colour of their status.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

export const TINTS = { Present: "#3fb57f", Late: "#e8a22b", Absent: "#e5604f", Excused: "#5b9ae0" };
const EMPTY = "#8b9095";
const GAP = { x: 2.3, z: 2.2 };

const box = (w, h, d, r = 0) =>
    r ? new RoundedBoxGeometry(w, h, d, 2, Math.min(r, w / 2.1, h / 2.1, d / 2.1)) : new THREE.BoxGeometry(w, h, d);
const cyl = (top, bottom, h, sides = 18) => new THREE.CylinderGeometry(top, bottom, h, sides);

function texture(width, height, draw) {
    const image = document.createElement("canvas");
    image.width = width;
    image.height = height;
    draw(image.getContext("2d"), width, height);
    const result = new THREE.CanvasTexture(image);
    result.colorSpace = THREE.SRGBColorSpace;
    result.anisotropy = 4;
    return result;
}

function materials() {
    const std = (color, roughness = 0.7, metalness = 0, extra = {}) =>
        new THREE.MeshStandardMaterial({ color, roughness, metalness, envMapIntensity: 0.35, ...extra });
    const planks = texture(512, 512, pen => {
        const tones = ["#b59069", "#ac8761", "#bd9972", "#a8835e"];
        for (let row = 0; row < 16; row++) {
            for (let column = -1; column < 4; column++) {
                pen.fillStyle = tones[(row * 3 + column * 5 + 20) % 4];
                pen.fillRect(column * 170 + (row * 67) % 170, row * 32, 168, 30);
            }
        }
    });
    planks.wrapS = planks.wrapT = THREE.RepeatWrapping;
    return {
        floor: std("#ffffff", 0.55, 0, { map: planks }),
        base: std("#2b2d30", 0.9), wall: std("#e6e2da", 0.9), trim: std("#2c3036", 0.45, 0.5),
        desk: std("#d9b88c", 0.45), wood: std("#8d5f3b", 0.5), metal: std("#8f959c", 0.3, 0.85),
        dark: std("#25282d", 0.55, 0.2), white: std("#f4f2ec", 0.6), cream: std("#d8ccb6", 0.95),
        seat: std("#3d5560", 0.9), coral: std("#c4603a", 0.9), leaf: std("#3f7048", 0.8),
        leaf2: std("#5d8a54", 0.8), pot: std("#b8623f", 0.75), tower: std("#9fb0bc", 0.9),
        glass: std("#bcd8de", 0.05, 0.1, { transparent: true, opacity: 0.16, depthWrite: false }),
        lit: new THREE.MeshBasicMaterial({ color: "#ffd58f" }),
    };
}

// Pieces that never move are merged into one mesh per material.
function batcher(library) {
    const buckets = new Map();
    const add = (geometry, material, x = 0, y = 0, z = 0, ry = 0, rx = 0, rz = 0) => {
        const piece = geometry.index ? geometry.toNonIndexed() : geometry.clone();
        geometry.dispose();
        piece.applyMatrix4(new THREE.Matrix4().compose(new THREE.Vector3(x, y, z),
            new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz)), new THREE.Vector3(1, 1, 1)));
        if (!buckets.has(material)) buckets.set(material, []);
        buckets.get(material).push(piece);
    };
    const flush = parent => {
        for (const [name, pieces] of buckets) {
            const mesh = new THREE.Mesh(mergeGeometries(pieces, false), library[name]);
            pieces.forEach(piece => piece.dispose());
            mesh.castShadow = !library[name].transparent && name !== "floor";
            mesh.receiveShadow = true;
            parent.add(mesh);
        }
        buckets.clear();
    };
    return { add, flush };
}

function chair(add, x, z) {
    add(box(0.56, 0.09, 0.52, 0.04), "seat", x, 0.5, z);
    add(box(0.54, 0.46, 0.08, 0.04), "seat", x, 0.93, z + 0.25);
    for (const dx of [-0.23, 0.23]) {
        add(box(0.05, 0.72, 0.05), "metal", x + dx, 0.36, z + 0.25);
        add(box(0.05, 0.47, 0.05), "metal", x + dx, 0.23, z - 0.2);
    }
}

function studentDesk(add, x, z, number) {
    add(box(1.3, 0.07, 0.7, 0.025), "desk", x, 0.76, z);
    for (const dx of [-0.57, 0.57]) {
        for (const dz of [-0.26, 0.26]) add(box(0.05, 0.73, 0.05), "metal", x + dx, 0.37, z + dz);
    }
    add(box(1.14, 0.2, 0.03), "wood", x, 0.6, z - 0.28);
    add(box(0.32, 0.025, 0.42, 0.005), "white", x - 0.2, 0.81, z + 0.02, (number % 5 - 2) * 0.09);
    add(box(0.02, 0.02, 0.26), "dark", x + 0.07, 0.82, z + 0.04, 0.3);
    if (number % 3 === 0) add(cyl(0.055, 0.045, 0.14), "coral", x + 0.45, 0.87, z - 0.16);
    if (number % 4 === 1) add(box(0.34, 0.09, 0.26, 0.01), "seat", x + 0.38, 0.84, z + 0.04, -0.25);
    chair(add, x, z + 0.68);
}

function plant(add, x, z, size = 1) {
    add(cyl(0.28 * size, 0.2 * size, 0.5 * size), "pot", x, 0.25 * size, z);
    const leaf = new THREE.IcosahedronGeometry(0.2 * size, 0);
    leaf.scale(1, 0.45, 0.7);
    for (let i = 0; i < 34; i++) {
        const angle = i * 2.4, height = (i / 34) * 0.95;
        const radius = (0.14 + Math.sin((i / 34) * Math.PI) * 0.26) * size;
        add(leaf.clone(), i % 3 ? "leaf" : "leaf2", x + Math.cos(angle) * radius, (0.6 + height) * size,
            z + Math.sin(angle) * radius, -angle, 0, 0.5);
    }
    leaf.dispose();
}

const chalkboard = (title, detail) => texture(1024, 400, (pen, width, height) => {
    pen.fillStyle = "#22443a";
    pen.fillRect(0, 0, width, height);
    pen.fillStyle = "#f2f0e8";
    pen.textAlign = "center";
    let size = 88;
    do { pen.font = `600 ${size}px Geist, system-ui, sans-serif`; size -= 4; } while (pen.measureText(title).width > width - 100 && size > 34);
    pen.fillText(title, width / 2, 170);
    pen.font = "400 52px Geist, system-ui, sans-serif";
    pen.fillStyle = "#bcd3c8";
    pen.fillText(detail, width / 2, 270);
    pen.fillRect(width * 0.3, 320, width * 0.4, 3);
});

const initials = name => name.split(/\s+/).slice(0, 2).map(word => word[0]?.toUpperCase() || "").join("");

// The student's photo in a circle, ringed with the colour of their status.
function token(student, photo) {
    const color = TINTS[student.status] || EMPTY;
    return texture(192, 192, pen => {
        pen.fillStyle = color;
        pen.beginPath();
        pen.arc(96, 96, 94, 0, 7);
        pen.fill();
        pen.fillStyle = "#f4f2ec";
        pen.beginPath();
        pen.arc(96, 96, 78, 0, 7);
        pen.fill();
        pen.save();
        pen.clip();
        if (photo) {
            const side = Math.min(photo.width, photo.height);
            pen.drawImage(photo, (photo.width - side) / 2, (photo.height - side) / 2, side, side, 18, 18, 156, 156);
        } else {
            pen.fillStyle = "#171a1e";
            pen.font = "600 68px Geist, system-ui, sans-serif";
            pen.textAlign = "center";
            pen.textBaseline = "middle";
            pen.fillText(initials(student.name), 96, 102);
        }
        pen.restore();
    });
}

function nameTag(name) {
    const first = name.split(" ")[0].slice(0, 12);
    const probe = document.createElement("canvas").getContext("2d");
    probe.font = "600 40px Geist, system-ui, sans-serif";
    const width = Math.ceil(probe.measureText(first).width) + 40;
    const map = texture(width, 64, pen => {
        pen.fillStyle = "#171a1e";
        pen.beginPath();
        pen.roundRect(0, 0, width, 64, 14);
        pen.fill();
        pen.fillStyle = "#f4f2ec";
        pen.font = probe.font;
        pen.textAlign = "center";
        pen.textBaseline = "middle";
        pen.fillText(first, width / 2, 34);
    });
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map, depthTest: false, toneMapped: false }));
    sprite.scale.set((0.27 * width) / 64, 0.27, 1);
    sprite.renderOrder = 4;
    return sprite;
}

/**
 * Puts the room inside `host`. Returns { update(students, title, detail) }.
 * Throws when the browser has no WebGL, so the page can keep its plain version.
 */
export function createRoom(host, { students = [], title = "", detail = "", sway = false, drag = true } = {}) {
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.domElement.setAttribute("aria-hidden", "true");
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
    const camera = new THREE.PerspectiveCamera(30, 1, 0.5, 300);
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const library = materials();
    const batch = batcher(library);
    const add = batch.add;

    // A narrow frame gets fewer seats in each row.
    const count = Math.max(students.length, 12);
    const columns = host.clientWidth > host.clientHeight * 1.1 ? Math.max(4, Math.ceil(Math.sqrt(count * 1.4))) : 3;
    const rows = Math.max(3, Math.ceil(count / columns));
    const width = columns * GAP.x + 2.8, depth = rows * GAP.z + 4.2;
    const left = -width / 2, back = -depth / 2;

    library.floor.map.repeat.set(width / 5, depth / 5);
    add(box(width, 0.02, depth), "floor");
    add(box(width + 0.3, 0.45, depth + 0.3, 0.06), "base", 0, -0.245, 0);

    // Back wall: the board in the middle, a window on each side and the town outside.
    const board = Math.min(6, width * 0.5), side = (width - board - 0.6) / 2;
    add(box(board + 0.6, 3.3, 0.2), "wall", 0, 1.65, back);
    add(box(board + 0.16, 1.96, 0.06), "wood", 0, 1.85, back + 0.12);
    add(box(board, 0.06, 0.14), "wood", 0, 0.9, back + 0.18);
    for (const sign of [-1, 1]) {
        const middle = sign * (board / 2 + 0.3 + side / 2);
        add(box(side, 0.9, 0.2), "wall", middle, 0.45, back);
        add(box(side, 0.3, 0.2), "wall", middle, 3.15, back);
        for (let i = 0; i <= 2; i++) add(box(0.09, 2.1, 0.22), "trim", middle + (i - 1) * (side / 2 - 0.05), 1.95, back);
        add(box(side, 0.06, 0.28), "trim", middle, 0.92, back);
        add(box(side, 2.1, 0.02), "glass", middle, 1.95, back);
    }
    for (let i = 0; i < Math.round(width / 1.5); i++) {
        const height = 1.5 + ((i * 53) % 29) / 10;
        const x = left + i * 1.55 + 0.5, z = back - 2.2 - ((i * 31) % 7) * 0.35;
        add(box(1.05, height + 1, 0.8), "tower", x, height / 2 - 0.5, z);
        for (let k = 0; k < 9; k++) {
            if ((i * 7 + k * 11) % 5 < 2) add(box(0.14, 0.18, 0.02), "lit", x - 0.3 + (k % 3) * 0.3, height - 0.3 - Math.floor(k / 3) * 0.45, z + 0.41);
        }
    }
    add(cyl(0.3, 0.3, 0.07, 32), "dark", board / 2 - 0.1, 3.05, back + 0.14, 0, Math.PI / 2);
    add(cyl(0.25, 0.25, 0.02, 32), "white", board / 2 - 0.1, 3.05, back + 0.19, 0, Math.PI / 2);
    add(box(0.025, 0.18, 0.02), "dark", board / 2 - 0.1, 3.11, back + 0.21);
    add(box(0.13, 0.025, 0.02), "dark", board / 2 - 0.04, 3.05, back + 0.21);

    // Left wall with bookshelves.
    add(box(0.2, 1.1, depth), "wall", left, 0.55, 0);
    add(box(0.26, 0.06, depth), "wood", left, 1.13, 0);
    const books = ["coral", "cream", "seat", "white"];
    for (let k = 0; k < Math.floor((depth - 2) / 2.6); k++) {
        const z = back + 2.4 + k * 2.6;
        add(box(0.4, 1.6, 1.9), "wood", left + 0.4, 0.8, z);
        for (let shelf = 0; shelf < 3; shelf++) {
            add(box(0.04, 0.42, 1.78), "dark", left + 0.6, 0.34 + shelf * 0.5, z);
            for (let n = 0; n < 11; n++) {
                add(box(0.08, 0.24 + ((n * 7 + shelf) % 4) * 0.03, 0.09), books[(n + shelf + k) % 4],
                    left + 0.65, 0.27 + shelf * 0.5, z - 0.78 + n * 0.156);
            }
        }
    }

    // Teacher's table with a laptop, a lamp and a pile of books.
    const tx = -board / 2 + 0.4, tz = back + 1.35;
    add(box(1.9, 0.08, 0.8, 0.03), "wood", tx, 0.82, tz);
    add(box(1.7, 0.72, 0.06), "wood", tx, 0.42, tz - 0.3);
    for (const dx of [-0.85, 0.85]) add(box(0.08, 0.8, 0.7), "wood", tx + dx, 0.4, tz);
    add(box(0.5, 0.025, 0.34, 0.008), "metal", tx, 0.875, tz);
    add(box(0.5, 0.32, 0.02, 0.008), "metal", tx, 1.03, tz - 0.2, 0, -0.25);
    books.forEach((tone, i) => add(box(0.4 - i * 0.03, 0.06, 0.3), tone, tx - 0.62, 0.89 + i * 0.061, tz, i * 0.2));
    add(cyl(0.09, 0.11, 0.03), "trim", tx + 0.68, 0.875, tz - 0.15);
    add(cyl(0.014, 0.014, 0.42, 8), "trim", tx + 0.68, 1.09, tz - 0.15);
    add(cyl(0.05, 0.13, 0.14), "coral", tx + 0.68, 1.34, tz - 0.15);

    plant(add, left + 0.6, back + 0.75, 1.25);
    plant(add, width / 2 - 0.6, back + 0.75, 1.2);
    plant(add, left + 0.6, depth / 2 - 0.65, 1.05);
    plant(add, width / 2 - 0.6, depth / 2 - 0.65, 0.9);

    // Desks fill from the front row.
    const places = [];
    for (let i = 0; i < columns * rows; i++) {
        const x = 0.35 + (i % columns - (columns - 1) / 2) * GAP.x;
        const z = back + 3.1 + Math.floor(i / columns) * GAP.z;
        add(box(1.9, 0.014, 1.7, 0.006), Math.floor(i / columns) % 2 ? "seat" : "cream", x, 0.018, z + 0.3);
        studentDesk(add, x, z, i);
        places.push({ x, z });
    }
    batch.flush(scene);

    const face = new THREE.Mesh(new THREE.PlaneGeometry(board, 1.84), new THREE.MeshStandardMaterial({ roughness: 0.95 }));
    face.position.set(0, 1.85, back + 0.16);
    scene.add(face);
    let written = "";
    const write = (heading, line) => {
        if (written === heading + line) return false;
        written = heading + line;
        face.material.map?.dispose();
        face.material.map = chalkboard(heading, line);
        face.material.needsUpdate = true;
        return true;
    };
    write(title, detail);

    // One photo token above each student's chair.
    const seats = new Map();
    students.forEach((student, i) => {
        const { x, z } = places[i];
        const badge = new THREE.Sprite(new THREE.SpriteMaterial({ depthTest: false, toneMapped: false }));
        badge.scale.setScalar(0.72);
        badge.position.set(x, 1.62, z + 0.66);
        badge.renderOrder = 3;
        const name = nameTag(student.name);
        name.position.set(x, 2.14, z + 0.66);
        const ring = new THREE.Mesh(new THREE.TorusGeometry(0.62, 0.03, 8, 48), new THREE.MeshBasicMaterial({ toneMapped: false }));
        ring.rotation.x = -Math.PI / 2;
        ring.position.set(x, 0.05, z + 0.68);
        scene.add(badge, name, ring);
        const seat = { student, badge, ring, photo: null, lit: 0 };
        seats.set(student.id, seat);
        paint(seat);
        if (student.photo) {
            const image = new Image();
            image.onload = () => { seat.photo = image; paint(seat); draw(); };
            image.src = student.photo;
        }
    });

    function paint(seat) {
        seat.badge.material.map?.dispose();
        seat.badge.material.map = token(seat.student, seat.photo);
        seat.badge.material.opacity = seat.student.status ? 1 : 0.85;
        seat.badge.material.needsUpdate = true;
        seat.ring.material.color.set(TINTS[seat.student.status] || EMPTY);
    }

    // Light follows the page theme: daylight, or evening with warm lamps.
    const sky = new THREE.HemisphereLight("#ffffff", "#7a6f62", 1);
    const sun = new THREE.DirectionalLight("#ffffff", 2);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.02;
    const reach = Math.max(width, depth) * 0.75;
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: 80 });
    const lamps = [[-width * 0.25, 0], [width * 0.25, depth * 0.2]].map(([x, z]) => {
        const lamp = new THREE.PointLight("#ffb765", 14, 11, 1.6);
        lamp.position.set(x, 2.8, z);
        return lamp;
    });
    scene.add(sky, sun);
    const theme = () => {
        const night = document.documentElement.dataset.theme === "dark";
        sky.intensity = night ? 0.6 : 0.95;
        sky.color.set(night ? "#a8b8d8" : "#ffffff");
        sun.intensity = night ? 0.8 : 2.1;
        sun.color.set(night ? "#b8c8ff" : "#fff0da");
        sun.position.set(night ? -8 : 8, 15, 10);
        lamps.forEach(lamp => night ? scene.add(lamp) : scene.remove(lamp));
        library.tower.color.set(night ? "#232a3a" : "#aab9c4");
        library.lit.color.set(night ? "#ffd58f" : "#dbe7ee");
        renderer.toneMappingExposure = night ? 1.05 : 0.95;
        renderer.shadowMap.needsUpdate = true;
        draw();
    };

    let turn = 0;
    function place(now) {
        const elevation = 0.6;
        const azimuth = 0.4 + turn + (sway && !still ? Math.sin(now / 5200) * 0.2 : 0);
        const half = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
        const distance = Math.max((width * (camera.aspect < 1.2 ? 1.12 : 0.96) + depth * 0.22) / 2 / half / camera.aspect,
                                  (depth * 0.62 + 3.0) / 2 / half) + depth * 0.25;
        camera.position.set(Math.sin(azimuth) * Math.cos(elevation) * distance, 0.5 + Math.sin(elevation) * distance,
                            Math.cos(azimuth) * Math.cos(elevation) * distance);
        camera.lookAt(0, 0.5, 0);
    }
    function draw(now = performance.now()) {
        place(now);
        renderer.render(scene, camera);
    }
    function resize() {
        if (!host.clientWidth || !host.clientHeight) return;
        renderer.setSize(host.clientWidth, host.clientHeight, false);
        camera.aspect = host.clientWidth / host.clientHeight;
        camera.updateProjectionMatrix();
        draw();
    }

    if (drag) {
        let from = null;
        renderer.domElement.addEventListener("pointerdown", event => {
            from = event.clientX;
            renderer.domElement.setPointerCapture(event.pointerId);
        });
        renderer.domElement.addEventListener("pointerup", () => from = null);
        renderer.domElement.addEventListener("pointercancel", () => from = null);
        renderer.domElement.addEventListener("pointermove", event => {
            if (from === null) return;
            turn = Math.max(-1.1, Math.min(0.55, turn - (event.clientX - from) / 260));
            from = event.clientX;
            draw();
        });
    }

    theme();
    new ResizeObserver(resize).observe(host);
    new MutationObserver(theme).observe(document.documentElement, { attributeFilter: ["data-theme"] });
    let visible = true;
    new IntersectionObserver(([entry]) => visible = entry.isIntersecting).observe(host);
    if (!still) {
        const frame = now => {
            if (visible) {
                seats.forEach(seat => {
                    const age = (now - seat.lit) / 1000;
                    seat.badge.position.y = 1.62 + (seat.lit && age < 1.8 ? Math.abs(Math.sin(age * 6)) * (1.8 - age) * 0.45 : 0);
                });
                draw(now);
            }
            requestAnimationFrame(frame);
        };
        requestAnimationFrame(frame);
    }
    // The board is drawn again once the page font has arrived.
    document.fonts?.ready.then(() => { written = ""; write(title, detail); draw(); });

    return {
        update(list, heading, line) {
            title = heading;
            detail = line;
            let changed = write(heading, line);
            list.forEach(student => {
                const seat = seats.get(student.id);
                if (seat && seat.student.status !== student.status) {
                    seat.student = { ...seat.student, status: student.status };
                    seat.lit = performance.now();
                    paint(seat);
                    changed = true;
                }
            });
            if (changed) draw();
        },
    };
}
