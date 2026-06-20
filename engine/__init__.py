"""engine — backend pieces for the Lumen roadmap copilot.

Submodules:
    sheet_loader    pulls the workbook tab into a DataFrame (cached)
    query_engine    in-memory DuckDB + schema + fuzzy name lookup
    instructions    the system prompt sent to the model
    toolkit         the two tools the agent is allowed to call
    agent_factory   wires the model + prompt + tools together
    transcriber     turns recorded audio into text
    voice_endpoint  HTTP route the browser posts audio to
"""
