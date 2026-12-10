// A small open 3D viewer for the demo: three.js + the pack's scene.glb.
//
// The agent never talks to it directly. It emits a viewer action
//   {type: "search-focus", assets: [{id, mark, level}], rooms: [{number, name, level}],
//    levels: [...], isolate: true, zoomMode: "fit"}
// and a viewer adapter applies it. To use the Autodesk Tandem viewer instead,
// write an adapter with the same apply(action) / reset() methods.

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const COLORS = { wall: 0xdcd8cf, slab: 0xb9b4aa, glass: 0x9cc3da, asset: 0x6f8ca3, hit: 0xe8590c, room: 0x2b6cb0 };

export class SceneViewer {
  constructor(container) {
    this.container = container;
    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.append(this.renderer.domElement);
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xeef0f2);
    this.camera = new THREE.PerspectiveCamera(40, 1, 0.3, 3000);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f98, 1.7));
    const sun = new THREE.DirectionalLight(0xffffff, 1.5);
    sun.position.set(80, 140, 60);
    this.scene.add(sun);

    this.materials = {
      wall: new THREE.MeshStandardMaterial({ color: COLORS.wall, roughness: 1, flatShading: true }),
      slab: new THREE.MeshStandardMaterial({ color: COLORS.slab, roughness: 1, flatShading: true }),
      glass: new THREE.MeshStandardMaterial({ color: COLORS.glass, roughness: 0.3, transparent: true, opacity: 0.35,
        depthWrite: false, flatShading: true }),
      asset: new THREE.MeshStandardMaterial({ color: COLORS.asset, roughness: 0.6, flatShading: true }),
      hit: new THREE.MeshStandardMaterial({ color: COLORS.hit, emissive: 0x7a2500, roughness: 0.5, flatShading: true }),
      ghost: new THREE.MeshStandardMaterial({ color: 0xbfc4ca, transparent: true, opacity: 0.08, depthWrite: false,
        flatShading: true }),
    };
    this.shell = [];          // {mesh, level, kind, minY}
    this.assets = new Map();  // mark -> mesh
    this.rooms = [];          // from scene.json
    this.levelBase = new Map();
    this.overlay = new THREE.Group();
    this.scene.add(this.overlay);
    this.onPick = null;

    new ResizeObserver(() => this.resize()).observe(container);
    this.renderer.domElement.addEventListener("pointerdown", (e) => { this.down = [e.clientX, e.clientY]; });
    this.renderer.domElement.addEventListener("pointerup", (e) => this.pick(e));
    this.renderer.setAnimationLoop(() => { this.controls.update(); this.renderer.render(this.scene, this.camera); });
  }

  async load(glbUrl, sceneJson) {
    const gltf = await new GLTFLoader().loadAsync(glbUrl);
    this.rooms = sceneJson.rooms || [];
    gltf.scene.traverse((node) => {
      if (!node.isMesh) return;
      const info = node.userData || {};
      node.geometry.computeBoundingBox();
      if (info.kind === "asset") {
        node.material = this.materials.asset;
        node.userData.base = this.materials.asset;
        this.assets.set(String(info.mark).toUpperCase(), node);
      } else {
        const material = this.materials[info.kind] || this.materials.wall;
        node.material = material;
        node.userData.base = material;
        this.shell.push({ mesh: node, level: info.level, kind: info.kind, minY: node.geometry.boundingBox.min.y });
      }
    });
    this.scene.add(gltf.scene);
    for (const room of this.rooms) {
      const base = this.levelBase.get(room.level);
      if (base === undefined || room.elevation < base) this.levelBase.set(room.level, room.elevation);
    }
    for (const mesh of this.assets.values()) {
      const level = mesh.userData.level;
      if (!this.levelBase.has(level)) this.levelBase.set(level, mesh.geometry.boundingBox.min.y - 2.5);
    }
    // Frame the building by its rooms and units, not by every element: a few
    // site or annotation elements sit far away and would shrink the view.
    this.home = new THREE.Box3();
    for (const room of this.rooms) {
      for (const [x, y] of room.footprint) {
        this.home.expandByPoint(new THREE.Vector3(x, room.elevation, -y));
        this.home.expandByPoint(new THREE.Vector3(x, room.elevation + Math.min(room.height, 6), -y));
      }
    }
    for (const mesh of this.assets.values()) this.home.expandByObject(mesh);
    if (this.home.isEmpty()) this.home.setFromObject(gltf.scene);
    this.resize();
    this.reset();
  }

  resize() {
    const { clientWidth: w, clientHeight: h } = this.container;
    if (!w || !h) return;
    this.renderer.setSize(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  reset() {
    for (const child of this.overlay.children) { child.geometry?.dispose(); child.material?.dispose(); }
    this.overlay.clear();
    for (const s of this.shell) { s.mesh.visible = true; s.mesh.material = s.mesh.userData.base; }
    for (const mesh of this.assets.values()) mesh.material = this.materials.asset;
    if (this.home) this.fit(this.home, 1.15, new THREE.Vector3(1, 0.75, 1.2));
  }

  // Apply an agent viewer action. Returns a one-line summary of what was shown.
  apply(action) {
    if (!action || action.type !== "search-focus") return "";
    this.reset();
    const marks = (action.assets || []).map((a) => String(a.mark || "").toUpperCase()).filter(Boolean);
    const hits = marks.map((m) => this.assets.get(m)).filter(Boolean);
    const rooms = (action.rooms || []).map((r) => this.findRoom(r)).filter(Boolean);
    const levels = new Set([...(action.levels || []), ...(action.assets || []).map((a) => a.level),
      ...rooms.map((r) => r.level)].filter(Boolean));

    // Cut away everything above the highest level in focus, ghost the rest.
    const bases = [...levels].map((l) => this.levelBase.get(l)).filter((v) => v !== undefined);
    const cut = bases.length ? Math.max(...bases) + 3.0 : Infinity;
    for (const s of this.shell) {
      s.mesh.visible = s.minY < cut;
      if (action.isolate) s.mesh.material = levels.has(s.level) && s.kind === "slab" ? s.mesh.userData.base
        : this.materials.ghost;
    }
    for (const mesh of this.assets.values()) mesh.material = action.isolate ? this.materials.ghost : this.materials.asset;
    for (const mesh of hits) mesh.material = this.materials.hit;
    const roomMeshes = rooms.map((r) => this.roomVolume(r));

    const box = new THREE.Box3();
    for (const m of [...hits, ...roomMeshes]) box.expandByObject(m);
    if (box.isEmpty() && bases.length) {
      for (const s of this.shell) if (levels.has(s.level) && s.kind === "slab") box.expandByObject(s.mesh);
    }
    if (!box.isEmpty()) this.fit(box, hits.length + roomMeshes.length > 1 ? 1.3 : 3.0, new THREE.Vector3(1, 1.1, 1.3));
    const parts = [];
    if (hits.length) parts.push(`${hits.length} of ${marks.length} assets found in the model`);
    if (rooms.length) parts.push(`${rooms.length} room volume${rooms.length > 1 ? "s" : ""}`);
    if (levels.size) parts.push(`cut above ${[...levels].join(", ")}`);
    return parts.join("; ");
  }

  findRoom(ref) {
    const number = String(ref.number || "").toUpperCase();
    return this.rooms.find((r) => number && r.number.toUpperCase() === number)
      || this.rooms.find((r) => ref.name && (r.name.endsWith(" " + ref.name) || ref.name.endsWith(" " + r.number)));
  }

  roomVolume(room) {
    const shape = new THREE.Shape(room.footprint.map(([x, y]) => new THREE.Vector2(x, y)));
    const geometry = new THREE.ExtrudeGeometry(shape, { depth: room.height, bevelEnabled: false });
    geometry.rotateX(-Math.PI / 2);  // Revit (x, y, up) -> scene (x, up, -y)
    geometry.translate(0, room.elevation, 0);
    const mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color: COLORS.room, transparent: true,
      opacity: 0.16, depthWrite: false }));
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geometry),
      new THREE.LineBasicMaterial({ color: COLORS.room }));
    this.overlay.add(mesh, edges);
    return mesh;
  }

  fit(box, margin, direction) {
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const radius = Math.max(size.length() / 2, 2.5);
    const dist = (radius * margin) / Math.sin((this.camera.fov * Math.PI) / 360);
    this.camera.position.copy(center).add(direction.clone().normalize().multiplyScalar(dist));
    this.camera.near = Math.max(dist / 200, 0.05);
    this.camera.far = dist * 50;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(center);
  }

  pick(event) {
    if (!this.down || Math.hypot(event.clientX - this.down[0], event.clientY - this.down[1]) > 4) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    const pointer = new THREE.Vector2(((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, this.camera);
    const hit = ray.intersectObjects([...this.assets.values()], false)[0];
    if (hit && this.onPick) this.onPick(hit.object.userData.mark);
  }
}
