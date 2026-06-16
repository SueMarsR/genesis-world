"""Self-test for the noVNC viewer chain (genesis-viewer:h20).

Builds a scene with show_viewer=True so the viewer must create a real on-screen
GLX window on Xvfb :99, steps a few frames, and exits 0. If the GL/display chain
is broken, scene.build() raises and this exits non-zero — no human eyeballs needed.

Run:  ./run_viewer.sh python docker-genesis/viewer_selftest.py
"""
import genesis as gs


def main():
    gs.init(backend=gs.gpu, precision="32", logging_level="info")
    scene = gs.Scene(
        show_viewer=True,
        viewer_options=gs.options.ViewerOptions(
            res=(1280, 800),
            run_in_thread=True,
        ),
    )
    scene.add_entity(gs.morphs.Plane())
    scene.add_entity(gs.morphs.Sphere(radius=0.2, pos=(0, 0, 1.0)))
    scene.build()
    print("[selftest] viewer window created OK — GLX/Xvfb chain works", flush=True)
    for i in range(120):
        scene.step()
    print("[selftest] stepped 120 frames with viewer open — PASS", flush=True)


if __name__ == "__main__":
    main()
