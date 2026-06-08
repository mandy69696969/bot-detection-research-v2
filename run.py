import uvicorn

if __name__ == "__main__":
    print("Starting Advanced Behavioral Bot Detection Server...")
    print("Access the frontend demo at: http://localhost:8000/demo/index.html")
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
