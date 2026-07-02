# Requirements & Setup

## 🐳 Docker Setup (Recommended - Contains Everything)

This is the **easiest and fastest way** to get started. All dependencies, OpenROAD, and the repository are pre-configured:

```bash
docker pull srimax3/illegal_placement:anuj
docker run -it srimax3/illegal_placement:anuj /bin/bash
```

Inside the container, you're ready to go:
- ✅ OpenROAD pre-built
- ✅ Python + all dependencies installed
- ✅ Repository pre-cloned
- ✅ Design files available
- ✅ All TCL/Python scripts ready

To run the agent:
```bash
cd <repo-path>
export OPENROUTER_API_KEY="your-key-here"
python agent/agent_v4.py --design jpeg_encoder --max-iterations 6
```

---

## Manual Setup (Advanced - For Local Installation)

### Python Dependencies

```bash
pip install -r requirements.txt
```

### requirements.txt

```
langchain>=0.1.0
langgraph>=0.0.1
langchain-openai>=0.1.0
openai>=1.0.0
python-dotenv>=1.0.0
```

## System Dependencies

- **Python 3.8+**
- **OpenROAD** (pre-built or from source)
  - See: https://github.com/The-OpenROAD-Project/OpenROAD
- **Tcl** (usually included with OpenROAD)
- **Bash** (for shell scripts)

## API Requirements

- **OpenRouter API Key** for LLM access
  - Sign up: https://openrouter.ai
  - Set environment: `export OPENROUTER_API_KEY="your-key-here"`

## Installation Steps (Manual)

1. **Clone repository:**
   ```bash
   git clone https://github.com/yourusername/mlcad-contest.git
   cd mlcad-contest
   ```

2. **Create Python environment:**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install Python dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Set up API key:**
   ```bash
   export OPENROUTER_API_KEY="your-openrouter-key"
   # Or create .env file with OPENROUTER_API_KEY=your-key
   ```

5. **Verify OpenROAD:**
   ```bash
   which openroad
   openroad --version
   ```

## Quick Test

```bash
# Extract metrics
python extraction/extract_fanout.py jpeg_encoder

# Check output
ls /root/database/jpeg_encoder/

# Run optimization agent
cd agent
python agent_v4.py --design jpeg_encoder --max-iterations 3
```

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `openroad: command not found` | Build OpenROAD or add to `$PATH` |
| `OPENROUTER_API_KEY not set` | Export API key or create `.env` file |
| `ModuleNotFoundError: langchain` | Run `pip install -r requirements.txt` |
| `Permission denied` on `.tcl` files | Run `chmod +x scripts/*.tcl` |
| **Easiest solution?** | Use `docker pull srimax3/illegal_placement:anuj` |

## See Also

- [Main README](README.md) — Project overview
- [Docker Image](https://hub.docker.com/) — Pre-configured container
- [Agent Module](agent/README.md) — Agent-specific setup
