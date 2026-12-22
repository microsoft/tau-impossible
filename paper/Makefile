# Build the CAIS submission.
#
#   make          -- build main.pdf
#   make author   -- build main-author.pdf, without review line numbers (no author block in the public copy)
#   make pages    -- build and report the body page count against the 9-page limit
#   make clean    -- remove build artifacts
#
# References and appendices do not count toward the CAIS page limit, so `pages'
# reports the body count separately from the total.

LATEXMK := latexmk
MAIN    := main

.PHONY: all author pages clean

all: $(MAIN).pdf

# -g forces a rebuild. latexmk's own dependency database has been observed to
# skip a genuine edit when the write lands in the same second as the previous
# build, which silently leaves a stale PDF for the page and claim checks to
# inspect. Correctness matters more here than a few seconds of build time.
$(MAIN).pdf: $(MAIN).tex $(wildcard sections/*.tex) references.bib
	$(LATEXMK) -g -pdf -interaction=nonstopmode -halt-on-error $(MAIN).tex

author: $(MAIN)-author.pdf

$(MAIN)-author.pdf: $(MAIN).tex $(wildcard sections/*.tex) references.bib
	$(LATEXMK) -g -pdf -interaction=nonstopmode -halt-on-error -jobname=$(MAIN)-author \
		-usepretex='\def\AuthorVersion{}' $(MAIN).tex

pages: $(MAIN).pdf
	@python3 scripts/check_pages.py $(MAIN).pdf

clean:
	$(LATEXMK) -C
	$(LATEXMK) -C -jobname=$(MAIN)-author
	rm -f $(MAIN).bbl $(MAIN).run.xml $(MAIN)-author.bbl $(MAIN)-author.run.xml
