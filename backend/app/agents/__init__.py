"""AI agents package: multi-agent view-bot detection.

Statistical (no external keys):
  baseline      A1 control-group percentiles
  chronobiology A2 24/7 activity clocks
  cadence       A3 typing-rhythm fingerprints
  farms         A4 bot-farm case builder (union-find)
  dialogue      B2 conversation-graph health
  sentinel      A5 real-time flags -> WebSocket
  viewer_anomalies  category-1 timeseries forensics

ML-hybrid:
  lexicon       B1 shingle templates & lexical diversity

LLM (local Ollama, optional):
  llm           model selection + generate()
"""
