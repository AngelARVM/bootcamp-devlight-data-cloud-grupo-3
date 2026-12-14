FROM python:3.14.11-trixie

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY load.py .
CMD ["python", "load.py"]
