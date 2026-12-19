FROM python:3.12-slim

WORKDIR /app
COPY mock-portal/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY mock-portal/ .
EXPOSE 5001
CMD ["python", "app.py"]
