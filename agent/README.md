# Agent Module

LLM-driven optimization agent for timing closure in OpenROAD.

## Files

- **agent_v4.py** — Main agent orchestrator
  - LanGraph state machine for iterative optimization
  - LLM integration (OpenRouter) for strategy discovery
  - Tool definitions for OpenROAD interaction
  
- **agent_optimization_helpers.tcl** — OpenROAD constraint library
  - High-level commands that consume extracted metrics
  - Converts design data → OpenROAD constraints
  - See `docs/agent_optimization_helpers_README.md` for full reference

## Quick Start

```bash
# Set API key
export OPENROUTER_API_KEY="your-key-here"

# Run agent on a design
python agent_v4.py \
  --design jpeg_encoder \
  --max-iterations 6 \
  --model moonshotai/kimi-k2.5
```

## Architecture

The agent uses a LanGraph workflow:

```
┌─────────────────────────────────┐
│    Read Design Metrics          │
│  (CSV extraction data)          │
└──────────────┬──────────────────┘
               │
┌──────────────▼──────────────────┐
│   Query OpenROAD for Status     │
│  (current timing/violations)    │
└──────────────┬──────────────────┘
               │
┌──────────────▼──────────────────┐
│   LLM Decides Strategy          │
│  (analyze + recommend next step)│
└──────────────┬──────────────────┘
               │
┌──────────────▼──────────────────┐
│  Generate & Execute TCL Script  │
│  (run optimization in OpenROAD) │
└──────────────┬──────────────────┘
               │
┌──────────────▼──────────────────┐
│   Measure Score Improvement     │
│  (has TNS/WNS/PPA improved?)   │
└──────────────┬──────────────────┘
               │
         Yes, improved?
          /         \
        YES         NO
        │           │
    [Loop]      [Stop]
```

## LLM Integration

- **Provider:** OpenRouter (vendor-agnostic)
- **Default Model:** moonshotai/kimi-k2.5
- **Context:** Design analysis + extraction metrics + OpenROAD reports
- **Output:** TCL commands for next optimization stage

## State Tracking

Agent maintains comprehensive state:
- `design_analysis` — Extracted characteristics
- `metrics_summary_text` — Current WNS/TNS/Power/Area
- `best_sfinal` — Best score seen so far
- `iteration_history` — Log of all attempts + scores
- `messages` — Full LLM conversation history

## Dependencies

```
langchain>=0.1.0
langgraph>=0.0.1
langchain-openai>=0.1.0
```

## See Also

- Main [README.md](../README.md)
- Technical [APPROACH.md](../docs/APPROACH.md)
- Constraint reference [agent_optimization_helpers_README.md](../docs/agent_optimization_helpers_README.md)
