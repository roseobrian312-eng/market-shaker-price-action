from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    cors_origins: str="http://localhost:3000"
    database_path: str="data/journal.sqlite3"
    monitor_enabled: bool=True
    openai_api_key: str=""
    openai_model: str="gpt-6-luna"
    ai_auto_enabled: bool=False
    ai_daily_limit: int=20
    ai_diagnostic_id: str=""
    analysis_access_code: str=""
    model_config=SettingsConfigDict(env_file=".env",extra="ignore")

settings=Settings()
