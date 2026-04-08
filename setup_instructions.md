# Setup Instructions

## Quick Start Guide

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Set Up Environment Variables

Copy `.env.example` to `.env` and fill in your API keys:

```bash
cp .env.example .env
```

Edit `.env` and add your OpenAI API key:
```
OPENAI_API_KEY=your_openai_api_key_here
```

### 3. Start Qdrant (Vector Database)

**Option A: Using Docker (Recommended)**
```bash
docker run -p 6333:6333 qdrant/qdrant
```

**Option B: Using Qdrant Cloud**
1. Sign up at https://cloud.qdrant.io
2. Create a cluster
3. Update `.env` with your Qdrant credentials

**Option C: Install Qdrant Locally**
Follow instructions at https://qdrant.tech/documentation/guides/installation/

### 4. Initialize Data (Optional)

The system will automatically create sample data on first run. If you want to pre-populate:

```bash
# Data files are already in the data/ directory
# FAQ, customers, and orders will be loaded automatically
```

### 5. Start the Backend API

```bash
python api.py
```

The API will be available at `http://localhost:8000`

### 6. Start the Frontend

In a new terminal:

```bash
streamlit run app.py
```

The UI will be available at `http://localhost:8501`

## Verification

1. Open `http://localhost:8501` in your browser
2. Try a sample query: "What is your return policy?"
3. Check that the agent selects a tool and responds

## Troubleshooting

### Qdrant Connection Error

If you see "Could not initialize Qdrant":
- Make sure Qdrant is running: `docker ps` (should show qdrant container)
- Check Qdrant is accessible: `curl http://localhost:6333/health`
- Update `QDRANT_HOST` and `QDRANT_PORT` in `.env` if needed

### OpenAI API Error

If you see API errors:
- Verify your `OPENAI_API_KEY` in `.env`
- Check your OpenAI account has credits
- Try using `gpt-3.5-turbo` instead of `gpt-4o-mini` (update in `config.py`)

### Port Already in Use

If ports 8000 or 8501 are in use:
- Change `API_PORT` in `.env` (for API)
- Use `streamlit run app.py --server.port 8502` (for UI)

## Next Steps

- Review the README.md for full documentation
- Try different query types to see tool selection
- Check metrics in the sidebar
- Explore the API documentation at `http://localhost:8000/docs`

