FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000 \
    DATA_DIR=/app/data \
    STORAGE_DIR=/app/data/uploads \
    OCR_LANG=ara+eng \
    OCR_DPI=120 \
    OCR_TIMEOUT=18 \
    OMP_THREAD_LIMIT=1

# LibreOffice from bookworm-backports (25.x): Debian 12's own 7.4 misplaces boxes and shapes of right-to-left Word
# documents; if the backport cannot be installed, the stable one is used so the image still builds
RUN echo "deb http://deb.debian.org/debian bookworm-backports main" > /etc/apt/sources.list.d/backports.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng poppler-utils fontconfig \
        fonts-liberation2 fonts-crosextra-carlito fonts-crosextra-caladea fonts-noto-core \
    && (apt-get install -y --no-install-recommends -t bookworm-backports \
            libreoffice-writer-nogui libreoffice-impress-nogui libreoffice-calc-nogui libreoffice-math-nogui \
        || apt-get install -y --no-install-recommends \
            libreoffice-writer-nogui libreoffice-impress-nogui libreoffice-calc-nogui libreoffice-math-nogui) \
    && (apt-get install -y --no-install-recommends fonts-hosny-amiri || echo "Amiri package unavailable, using bundled font") \
    && rm -rf /var/lib/apt/lists/* \
    && (soffice --version || true)

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Arabic fonts for Word documents: compact copies with Word's line height (deploy/fonts), Amiri, and the aliases
RUN mkdir -p /usr/share/fonts/truetype/platform \
    && cp deploy/fonts/*.ttf /usr/share/fonts/truetype/platform/ \
    && (fc-list | grep -qi "Amiri" || cp static/fonts/Amiri-*.ttf /usr/share/fonts/truetype/platform/) \
    && cp deploy/fonts-arabic.conf /etc/fonts/conf.d/60-arabic-aliases.conf && fc-cache -f >/dev/null \
    && fc-list | grep -q "Naskh Compact"
RUN mkdir -p "$DATA_DIR" static/fonts \
    && for f in Amiri-Regular Amiri-Bold; do \
         [ -f "static/fonts/$f.ttf" ] || cp "$(fc-list | grep -m1 "$f" | cut -d: -f1)" "static/fonts/$f.ttf"; \
       done \
    && tesseract --list-langs | grep -q ara \
    && python -c "import main, db, safety, uploads, user_files, lesson_builder, pdf_text, curriculum_planner, class_activities, data_cleaner, grade_calc, study_timer, study_planner, pdf_ocr, pdf_embedded, pdf_splitter, doc_convert, images_pdf, hijridate, pymupdf, pytesseract, openpyxl, pptx; import exporters; exporters._register_fonts(); assert doc_convert.word_available()"

EXPOSE 8000
# FORWARDED_ALLOW_IPS: set it to your proxy's address when known, so clients cannot spoof X-Forwarded-For
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-*}\" --no-server-header"]
