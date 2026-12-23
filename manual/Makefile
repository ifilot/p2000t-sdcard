# Handleiding bouwen:     make            -> build/handleiding.pdf
# Tekeningen opnieuw:     make tekeningen (Blender, zie README.md)
# Schermafbeeldingen:     make schermen   (uit ../img/ezlaunch-*.png)
# Kleurenfoto README:     make foto       (-> ../img/p2000t-sdcard-cartridge.jpg)
.PHONY: all pdf tekeningen schermen foto clean

all: pdf

pdf:
	latexmk

tekeningen:
	python3 render/render.py

schermen:
	python3 render/schermen.py

foto:
	python3 render/photo.py

clean:
	rm -rf build
