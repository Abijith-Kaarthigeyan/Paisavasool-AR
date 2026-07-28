import pathlib

from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from src.config.settings import settings
from src.core.llm.groq_keys import iter_groq_api_keys
from src.observability.logging.logger import logger
from src.schemas.email_intake import EmailIntakeResponseSchema

PROMPTS_DIR = (
    pathlib.Path(__file__).parent.parent.parent / "control" / "agents" / "prompts"
)


class EmailIntakeClassificationAgent:
    """Agent responsible for classifying incoming AR emails into PAYMENT, DISPUTE, PROMISE, or OTHER.

    Uses OpenRouter with Gemini 2.5 Flash as primary, fallbacking through DeepSeek and Qwen,
    then Direct Gemini, and finally Groq (primary key, then Groq API 2 key).
    """

    def __init__(self) -> None:
        """Initializes the classification agent by loading prompt templates."""
        prompt_path = PROMPTS_DIR / "email_classification_prompt.txt"
        with open(prompt_path, encoding="utf-8") as f:
            self.system_prompt_template = f.read()

    async def classify(self, raw_content: str) -> EmailIntakeResponseSchema:
        """Classifies the normalized email raw content.

        Args:
            raw_content: Normalized email subject, body, and attachment texts.

        Returns:
            The parsed EmailIntakeResponseSchema object.

        Raises:
            Exception: If all LLM model endpoints fail or are unconfigured.
        """
        openrouter_key = settings.OPENROUTER_API_KEY
        direct_gemini_key = settings.GEMINI_API_KEY

        # 1. Try OpenRouter Fallback Chain
        if (
            openrouter_key
            and not openrouter_key.startswith("mock-")
            and openrouter_key.strip() != ""
        ):
            models_to_try = [
                "google/gemini-2.5-flash",
                "deepseek/deepseek-chat",
                "qwen/qwen-2.5-72b-instruct",
            ]

            for model in models_to_try:
                try:
                    logger.info(
                        "Attempting email classification with OpenRouter model: %s",
                        model,
                    )
                    llm = ChatOpenAI(
                        openai_api_base="https://openrouter.ai/api/v1",
                        openai_api_key=openrouter_key.strip(),
                        model=model,
                        max_tokens=800,
                        temperature=0.0,
                    )
                    structured_llm = llm.with_structured_output(
                        EmailIntakeResponseSchema
                    )
                    prompt = ChatPromptTemplate.from_template(
                        self.system_prompt_template
                    )
                    chain = prompt | structured_llm

                    result = await chain.ainvoke({"email_content": raw_content})
                    if result:
                        logger.info(
                            "OpenRouter classification succeeded with model: %s", model
                        )
                        return result
                except Exception as e:
                    logger.warning(
                        "OpenRouter classification failed with model %s: %s",
                        model,
                        str(e),
                    )

        # 2. Fallback to Direct Gemini
        if (
            direct_gemini_key
            and not direct_gemini_key.startswith("mock-")
            and direct_gemini_key.strip() != ""
        ):
            try:
                logger.info(
                    "Attempting direct Gemini API fallback with model: %s",
                    settings.GEMINI_MODEL_NAME,
                )
                llm = ChatGoogleGenerativeAI(
                    google_api_key=direct_gemini_key.strip(),
                    model=settings.GEMINI_MODEL_NAME,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(EmailIntakeResponseSchema)
                prompt = ChatPromptTemplate.from_template(self.system_prompt_template)
                chain = prompt | structured_llm

                result = await chain.ainvoke({"email_content": raw_content})
                if result:
                    logger.info("Direct Gemini API fallback classification succeeded.")
                    return result
            except Exception as e:
                logger.error(
                    "Direct Gemini API fallback classification failed: %s", str(e)
                )

        # 3. Fallback to Groq (primary key, then Groq API 2 key)
        for groq_label, groq_key in iter_groq_api_keys():
            try:
                logger.info(
                    "Attempting %s fallback with model: %s",
                    groq_label,
                    settings.GROQ_MODEL_NAME,
                )
                llm = ChatOpenAI(
                    openai_api_base="https://api.groq.com/openai/v1",
                    openai_api_key=groq_key,
                    model=settings.GROQ_MODEL_NAME,
                    max_tokens=800,
                    temperature=0.0,
                )
                structured_llm = llm.with_structured_output(
                    EmailIntakeResponseSchema, method="function_calling"
                )
                prompt = ChatPromptTemplate.from_template(self.system_prompt_template)
                chain = prompt | structured_llm

                result = await chain.ainvoke({"email_content": raw_content})
                if result:
                    logger.info("%s fallback classification succeeded.", groq_label)
                    return result
            except Exception as e:
                logger.error(
                    "%s fallback classification failed: %s", groq_label, str(e)
                )

        # 4. All failed or no keys configured
        logger.error("No valid LLM configurations succeeded or keys are missing/mock.")
        raise ValueError(
            "Email classification agent failed: all LLM engines unavailable."
        )
