from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    deriv_app_id: str = ""
    cors_origins: str = "http://localhost:3000"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
