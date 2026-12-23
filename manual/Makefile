# Handleiding bouwen:     make            -> build/handleiding.pdf
# Tekeningen opnieuw:     make tekeningen (Blender, zie README.md)
# Schermafbeeldingen:     make schermen   (uit ../img/ezlaunch-*.png)
.PHONY: all pdf tekeningen schermen clean

all: pdf

pdf:
	latexmk

tekeningen:
	python3 render/render.py

schermen:
	python3 render/schermen.py

clean:
	rm -rf build
