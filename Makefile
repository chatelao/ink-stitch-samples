.PHONY: all render pdf validate clean

RENDER_MODE ?= auto
VERSION ?= local-dev

all: render pdf validate

render:
	python3 scripts/render_stitches.py --mode $(RENDER_MODE)

pdf:
	python3 scripts/build_pdf.py --version $(VERSION) --output dist/inkstitch_sticharten_referenz.pdf

validate:
	python3 scripts/validate_pdf.py --pdf dist/inkstitch_sticharten_referenz.pdf --proof dist/visual_verification_sheet.png

clean:
	rm -rf build dist
