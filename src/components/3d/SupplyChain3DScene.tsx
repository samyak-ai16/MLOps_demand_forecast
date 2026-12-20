import React, { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { NetworkNode, NetworkConnection } from "@/lib/api";
import { Network, AlertTriangle } from "lucide-react";

interface PositionedNode extends NetworkNode {
  position: [number, number, number];
}

interface SupplyChain3DSceneProps {
  nodes: NetworkNode[];
  connections: NetworkConnection[];
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
}

function computeNodePositions(nodes: NetworkNode[]): PositionedNode[] {
  if (nodes.length === 0) return [];

  // Use geo coordinates when all (or majority) nodes provide latitude/longitude
  const geoNodes = nodes.filter(
    (n) => typeof n.latitude === "number" && typeof n.longitude === "number"
  );
  const useGeo = geoNodes.length > 0 && geoNodes.length === nodes.length && nodes.length > 1;

  if (useGeo) {
    const lats = geoNodes.map((n) => n.latitude as number);
    const lngs = geoNodes.map((n) => n.longitude as number);
    const midLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const midLng = (Math.min(...lngs) + Math.max(...lngs)) / 2;
    const span = Math.max(
      0.5,
      Math.max(...lats) - Math.min(...lats),
      Math.max(...lngs) - Math.min(...lngs)
    );
    const scale = 18 / span;

    return nodes.map((n) => {
      const x = ((n.longitude as number) - midLng) * scale;
      const z = -((n.latitude as number) - midLat) * scale;
      const y = n.facility_type === "hub" ? 2.5 : n.facility_type === "warehouse" ? 1.0 : -0.5;
      return { ...n, position: [x, y, z] };
    });
  }

  // Hierarchical / radial layout: hubs in inner ring, warehouses in middle tier, stores around parent hub or outer ring
  const hubs = nodes.filter((n) => n.facility_type === "hub");
  const warehouses = nodes.filter((n) => n.facility_type === "warehouse");
  const stores = nodes.filter((n) => n.facility_type !== "hub" && n.facility_type !== "warehouse");

  const posMap = new Map<string, [number, number, number]>();

  hubs.forEach((h, i) => {
    if (hubs.length === 1) {
      posMap.set(h.id, [0, 2.5, 0]);
    } else {
      const angle = (i / hubs.length) * Math.PI * 2;
      posMap.set(h.id, [Math.cos(angle) * 6, 2.5, Math.sin(angle) * 6]);
    }
  });

  warehouses.forEach((w, i) => {
    const angle = (i / Math.max(1, warehouses.length)) * Math.PI * 2 + 0.5;
    posMap.set(w.id, [Math.cos(angle) * 11, 1.0, Math.sin(angle) * 11]);
  });

  // Group stores by parent_hub_id so they orbit near their supplying hub
  const storesByParent = new Map<string, NetworkNode[]>();
  stores.forEach((s) => {
    const key = s.parent_hub_id || "__root__";
    const list = storesByParent.get(key) || [];
    list.push(s);
    storesByParent.set(key, list);
  });

  storesByParent.forEach((group, parentKey) => {
    const anchor = posMap.get(parentKey) || [0, 0, 0];
    group.forEach((s, i) => {
      const baseAngle = Math.atan2(anchor[2], anchor[0]) || 0;
      const spread = group.length === 1 ? 0 : ((i / (group.length - 1)) - 0.5) * 1.4;
      const radius = parentKey === "__root__" ? 14 : 6.5;
      const angle = baseAngle + spread + (parentKey === "__root__" ? (i / group.length) * Math.PI * 2 : 0);
      posMap.set(s.id, [
        anchor[0] + Math.cos(angle) * radius,
        -0.8,
        anchor[2] + Math.sin(angle) * radius,
      ]);
    });
  });

  return nodes.map((n) => ({
    ...n,
    position: posMap.get(n.id) || [0, 0, 0],
  }));
}

export function SupplyChain3DScene({
  nodes,
  connections,
  loading = false,
  error = null,
  onRetry,
}: SupplyChain3DSceneProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const positionedNodes = useMemo(() => computeNodePositions(nodes), [nodes]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  useEffect(() => {
    if (positionedNodes.length === 0) {
      setSelectedNodeId(null);
      return;
    }
    setSelectedNodeId((prev) =>
      prev && positionedNodes.some((n) => n.id === prev) ? prev : positionedNodes[0].id
    );
  }, [positionedNodes]);

  const selectedNode = useMemo(
    () => positionedNodes.find((n) => n.id === selectedNodeId) || null,
    [positionedNodes, selectedNodeId]
  );

  useEffect(() => {
    const container = containerRef.current;
    if (!container || positionedNodes.length === 0) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x181e26);
    scene.fog = new THREE.FogExp2(0x181e26, 0.018);

    const camera = new THREE.PerspectiveCamera(
      45,
      container.clientWidth / Math.max(1, container.clientHeight),
      0.1,
      1000
    );
    camera.position.set(0, 22, 28);
    camera.lookAt(0, 0, 0);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setSize(container.clientWidth, container.clientHeight);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    scene.add(new THREE.AmbientLight(0xffffff, 0.75));
    const dirLight = new THREE.DirectionalLight(0xffffff, 1.2);
    dirLight.position.set(10, 30, 20);
    scene.add(dirLight);
    const pointLight = new THREE.PointLight(0x00adb5, 3.0, 50);
    pointLight.position.set(0, 10, 0);
    scene.add(pointLight);

    const grid = new THREE.GridHelper(40, 40, 0x00adb5, 0x2d343f);
    grid.position.y = -3.5;
    scene.add(grid);

    const nodeMeshes: { mesh: THREE.Mesh; node: PositionedNode }[] = [];
    const nodeMap = new Map<string, PositionedNode>();
    positionedNodes.forEach((n) => nodeMap.set(n.id, n));

    positionedNodes.forEach((node) => {
      let color = 0x6366f1; // warehouse default
      let radius = 1.1;

      if (node.facility_type === "hub") {
        color = 0x00adb5;
        radius = 1.6;
      } else if (node.facility_type === "store") {
        color = 0x10b981;
        radius = 0.85;
      }

      if (node.status === "critical") {
        color = 0xef4444;
      } else if (node.status === "congested") {
        color = 0xf59e0b;
      }

      const geo = new THREE.SphereGeometry(radius, 32, 32);
      const mat = new THREE.MeshStandardMaterial({
        color,
        roughness: 0.25,
        metalness: 0.75,
        emissive: color,
        emissiveIntensity: node.status === "critical" ? 0.55 : 0.25,
      });

      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set(...node.position);
      mesh.userData = { node };
      scene.add(mesh);
      nodeMeshes.push({ mesh, node });

      if (node.facility_type === "hub" || node.status === "critical" || node.status === "congested") {
        const ringGeo = new THREE.RingGeometry(radius * 1.3, radius * 1.5, 32);
        const ringMat = new THREE.MeshBasicMaterial({
          color,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.6,
        });
        const ring = new THREE.Mesh(ringGeo, ringMat);
        ring.rotation.x = Math.PI / 2;
        ring.position.set(...node.position);
        scene.add(ring);
      }
    });

    const particleSystems: { curve: THREE.QuadraticBezierCurve3; particles: THREE.Points }[] = [];

    connections.forEach((conn) => {
      const src = nodeMap.get(conn.source_id);
      const dst = nodeMap.get(conn.target_id);
      if (!src || !dst) return;

      const v1 = new THREE.Vector3(...src.position);
      const v2 = new THREE.Vector3(...dst.position);
      const mid = new THREE.Vector3().addVectors(v1, v2).multiplyScalar(0.5);
      mid.y += 2.2;

      const curve = new THREE.QuadraticBezierCurve3(v1, mid, v2);
      const tubeColor =
        conn.status === "delayed" ? 0xf59e0b : conn.status === "inactive" ? 0x6b7280 : 0x393e46;
      const tubeGeo = new THREE.TubeGeometry(curve, 32, 0.06, 8, false);
      const tubeMat = new THREE.MeshBasicMaterial({
        color: tubeColor,
        transparent: true,
        opacity: conn.status === "inactive" ? 0.35 : 0.75,
      });
      scene.add(new THREE.Mesh(tubeGeo, tubeMat));

      if (conn.status !== "inactive") {
        const pCount = 8;
        const pPositions = new Float32Array(pCount * 3);
        const pGeo = new THREE.BufferGeometry();
        pGeo.setAttribute("position", new THREE.BufferAttribute(pPositions, 3));
        const pMat = new THREE.PointsMaterial({
          color: conn.status === "delayed" ? 0xf59e0b : 0x00adb5,
          size: 0.35,
          transparent: true,
          opacity: 0.9,
        });
        const particles = new THREE.Points(pGeo, pMat);
        scene.add(particles);
        particleSystems.push({ curve, particles });
      }
    });

    const raycaster = new THREE.Raycaster();
    const mouse = new THREE.Vector2();

    const onClick = (e: MouseEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(mouse, camera);
      const hits = raycaster.intersectObjects(nodeMeshes.map((m) => m.mesh));
      if (hits.length > 0) {
        const found = hits[0].object.userData.node as PositionedNode;
        if (found) setSelectedNodeId(found.id);
      }
    };
    renderer.domElement.addEventListener("click", onClick);

    let angle = 0;
    let animId: number;
    let particleOffset = 0;

    const animate = () => {
      animId = requestAnimationFrame(animate);
      angle += 0.002;
      camera.position.x = Math.sin(angle) * 30;
      camera.position.z = Math.cos(angle) * 30;
      camera.lookAt(0, 0.5, 0);

      particleOffset = (particleOffset + 0.006) % 1.0;
      particleSystems.forEach(({ curve, particles }) => {
        const posAttr = particles.geometry.attributes.position as THREE.BufferAttribute;
        const arr = posAttr.array as Float32Array;
        for (let i = 0; i < 8; i++) {
          const t = (particleOffset + i * 0.125) % 1.0;
          const pt = curve.getPoint(t);
          arr[i * 3] = pt.x;
          arr[i * 3 + 1] = pt.y;
          arr[i * 3 + 2] = pt.z;
        }
        posAttr.needsUpdate = true;
      });

      renderer.render(scene, camera);
    };
    animate();

    const handleResize = () => {
      if (!container) return;
      camera.aspect = container.clientWidth / Math.max(1, container.clientHeight);
      camera.updateProjectionMatrix();
      renderer.setSize(container.clientWidth, container.clientHeight);
    };
    window.addEventListener("resize", handleResize);

    return () => {
      cancelAnimationFrame(animId);
      renderer.domElement.removeEventListener("click", onClick);
      window.removeEventListener("resize", handleResize);
      renderer.dispose();
    };
  }, [positionedNodes, connections]);

  if (loading) {
    return (
      <div className="w-full h-[520px] rounded-3xl border border-border/80 bg-[#181e26] flex items-center justify-center text-sm text-gray-300">
        Loading live supply chain network topology...
      </div>
    );
  }

  if (error) {
    return (
      <div className="w-full h-[520px] rounded-3xl border border-rose-500/40 bg-[#181e26] flex flex-col items-center justify-center gap-3 p-6 text-center">
        <AlertTriangle className="size-8 text-rose-400" />
        <div className="text-sm font-bold text-white">Failed to load network topology</div>
        <p className="text-xs text-gray-400 max-w-md">{error}</p>
        {onRetry && (
          <button
            onClick={onRetry}
            className="px-4 py-2 text-xs font-semibold rounded-xl bg-[#00adb5] text-white cursor-pointer"
          >
            Retry
          </button>
        )}
      </div>
    );
  }

  if (positionedNodes.length === 0) {
    return (
      <div className="w-full h-[520px] rounded-3xl border border-border/80 bg-[#181e26] flex flex-col items-center justify-center gap-2 p-6 text-center">
        <Network className="size-8 text-[#00adb5]" />
        <div className="text-sm font-bold text-white">No facilities registered yet</div>
        <p className="text-xs text-gray-400">
          Register hubs, warehouses, and stores in Warehouse Management to populate the 3D supply network.
        </p>
      </div>
    );
  }

  return (
    <div className="relative w-full h-[520px] rounded-3xl overflow-hidden border border-border/80 bg-[#181e26] shadow-xl">
      <div ref={containerRef} className="w-full h-full cursor-pointer" />

      {/* Title Badge */}
      <div className="absolute top-4 left-4 z-10 flex items-center gap-3 bg-[#222831]/85 backdrop-blur-md border border-[#393e46] px-4 py-2.5 rounded-2xl shadow-lg">
        <Network className="size-4 text-[#00adb5]" />
        <div>
          <h4 className="text-xs font-bold text-white tracking-wide">Live 3D Supply Network</h4>
          <p className="text-[10px] text-gray-400">
            {nodes.length} facilities • {connections.length} active/monitored routes
          </p>
        </div>
      </div>

      {/* Legend */}
      <div className="absolute top-4 right-4 z-10 hidden sm:flex items-center gap-3 bg-[#222831]/85 backdrop-blur-md border border-[#393e46] px-4 py-2 rounded-2xl text-[11px] text-gray-300">
        <div className="flex items-center gap-1.5"><span className="size-3 rounded-full bg-[#00adb5]" /> Hub</div>
        <div className="flex items-center gap-1.5"><span className="size-2.5 rounded-full bg-indigo-500" /> Warehouse</div>
        <div className="flex items-center gap-1.5"><span className="size-2 rounded-full bg-emerald-500" /> Store</div>
        <div className="flex items-center gap-1.5"><span className="size-2.5 rounded-full bg-amber-500" /> Congested</div>
      </div>

      {/* Selected Node Details */}
      {selectedNode && (
        <div className="absolute bottom-4 left-4 z-10 w-80 bg-[#222831]/95 backdrop-blur-md border border-[#393e46] rounded-2xl p-4 shadow-2xl text-white">
          <div className="flex items-start justify-between border-b border-[#393e46] pb-2 mb-2.5">
            <div>
              <span className="text-[10px] uppercase font-bold text-[#00adb5]">
                {selectedNode.facility_type} Node • {selectedNode.city || selectedNode.id}
              </span>
              <h5 className="text-sm font-bold mt-0.5">{selectedNode.name}</h5>
            </div>
            <span
              className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                selectedNode.status === "critical"
                  ? "bg-rose-500/20 text-rose-400 border border-rose-500/30"
                  : selectedNode.status === "congested"
                  ? "bg-amber-500/20 text-amber-400 border border-amber-500/30"
                  : "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
              }`}
            >
              {selectedNode.status.toUpperCase()}
            </span>
          </div>

          <div className="space-y-1.5 text-xs text-gray-300">
            <div className="flex justify-between">
              <span>Weekly Throughput:</span>
              <span className="font-semibold text-white">{selectedNode.throughput}</span>
            </div>
            <div className="flex justify-between">
              <span>Average Lead Time:</span>
              <span className="font-semibold text-white">{selectedNode.lead_time_days} days</span>
            </div>
            <div className="flex justify-between">
              <span>Utilization:</span>
              <span className="font-semibold text-white">{selectedNode.utilization_pct}%</span>
            </div>
            <div className="flex justify-between">
              <span>On-Hand Inventory:</span>
              <span className="font-bold text-[#00adb5]">{selectedNode.inventory_units.toLocaleString()} units</span>
            </div>
          </div>

          <div className="mt-3 pt-2 border-t border-[#393e46] text-[10px] text-gray-400 flex items-center justify-between">
            <span>Click any node to inspect facility metrics</span>
            <span className="text-[#00adb5] font-semibold">Live API</span>
          </div>
        </div>
      )}
    </div>
  );
}
