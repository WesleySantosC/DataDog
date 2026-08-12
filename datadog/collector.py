import os
import sys
import logging
from datetime import date, datetime, timezone

import requests
import psycopg2
from psycopg2.extras import execute_values
from dotenv import load_dotenv

load_dotenv()

DD_API_KEY = os.getenv("DD_API_KEY")
DD_APP_KEY = os.getenv("DD_APP_KEY")
DD_SITE = os.getenv("DD_SITE", "datadoghq.com")

POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")
POSTGRES_DB = os.getenv("POSTGRES_DB", "datadog_cost")
POSTGRES_USER = os.getenv("POSTGRES_USER", "postgres")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD")

if not DD_API_KEY:
    raise RuntimeError("DD_API_KEY não configurada")

if not DD_APP_KEY:
    raise RuntimeError("DD_APP_KEY não configurada")

if not POSTGRES_PASSWORD:
    raise RuntimeError("POSTGRES_PASSWORD não configurada")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

logger = logging.getLogger(__name__)

DATADOG_URL = (
    f"https://api.{DD_SITE}"
    "/api/v2/usage/estimated_cost"
)


def get_datadog_cost():

    headers = {
        "Accept": "application/json",
        "DD-API-KEY": DD_API_KEY,
        "DD-APPLICATION-KEY": DD_APP_KEY,
    }

    today = date.today()

    params = {
        "start_month": today.strftime("%Y-%m"),
        "end_month": today.strftime("%Y-%m"),
    }

    logger.info("Consultando Datadog...")
    logger.info("URL: %s", DATADOG_URL)
    logger.info("Período: %s", today.strftime("%Y-%m"))

    response = requests.get(
        DATADOG_URL,
        headers=headers,
        params=params,
        timeout=30,
    )

    if response.status_code != 200:
        logger.error(
            "Datadog retornou HTTP %s",
            response.status_code,
        )
        logger.error(response.text)

        response.raise_for_status()

    return response.json()

def get_db_connection():

    return psycopg2.connect(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        database=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
    )

def create_table(conn):

    sql = """
    CREATE TABLE IF NOT EXISTS datadog_cost (
        id BIGSERIAL PRIMARY KEY,

        reference_date DATE NOT NULL,

        account_name VARCHAR(255),
        account_public_id VARCHAR(255),
        org_name VARCHAR(255),
        public_id VARCHAR(255),
        region VARCHAR(100),

        total_cost NUMERIC(18, 6),

        product_name VARCHAR(255),
        charge_type VARCHAR(100),
        cost NUMERIC(18, 6),

        collected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

        UNIQUE (
            reference_date,
            public_id,
            product_name,
            charge_type
        )
    );
    """

    with conn.cursor() as cursor:
        cursor.execute(sql)

    conn.commit()

    logger.info("Tabela verificada/criada.")

def parse_datadog_response(payload):

    rows = []

    data = payload.get("data", [])

    for item in data:

        attributes = item.get("attributes", {})

        reference_date = attributes.get("date")

        if reference_date:
            reference_date = datetime.fromisoformat(
                reference_date.replace("Z", "+00:00")
            ).date()

        account_name = attributes.get("account_name")
        account_public_id = attributes.get("account_public_id")

        org_name = attributes.get("org_name")
        public_id = attributes.get("public_id")

        region = attributes.get("region")

        total_cost = attributes.get("total_cost")

        charges = attributes.get("charges", [])

        if not charges:

            rows.append(
                (
                    reference_date,
                    account_name,
                    account_public_id,
                    org_name,
                    public_id,
                    region,
                    total_cost,
                    None,
                    None,
                    None,
                )
            )

        else:

            for charge in charges:

                product_name = charge.get("product_name")
                charge_type = charge.get("charge_type")
                cost = charge.get("cost")

                rows.append(
                    (
                        reference_date,
                        account_name,
                        account_public_id,
                        org_name,
                        public_id,
                        region,
                        total_cost,
                        product_name,
                        charge_type,
                        cost,
                    )
                )

    return rows

def save_to_database(conn, rows):

    if not rows:
        logger.warning("Nenhum registro recebido do Datadog.")
        return

    sql = """
    INSERT INTO datadog_cost (
        reference_date,
        account_name,
        account_public_id,
        org_name,
        public_id,
        region,
        total_cost,
        product_name,
        charge_type,
        cost
    )
    VALUES %s

    ON CONFLICT (
        reference_date,
        public_id,
        product_name,
        charge_type
    )
    DO UPDATE SET
        account_name = EXCLUDED.account_name,
        account_public_id = EXCLUDED.account_public_id,
        org_name = EXCLUDED.org_name,
        region = EXCLUDED.region,
        total_cost = EXCLUDED.total_cost,
        cost = EXCLUDED.cost,
        collected_at = NOW();
    """

    with conn.cursor() as cursor:

        execute_values(
            cursor,
            sql,
            rows,
        )

    conn.commit()

    logger.info(
        "%d registros gravados no PostgreSQL.",
        len(rows),
    )

def main():

    logger.info("======================================")
    logger.info("Datadog Cost Collector")
    logger.info("======================================")

    try:
        payload = get_datadog_cost()

        logger.info("Resposta recebida do Datadog.")

        rows = parse_datadog_response(payload)

        logger.info(
            "Registros processados: %d",
            len(rows),
        )

        conn = get_db_connection()

        try:

            create_table(conn)

            save_to_database(
                conn,
                rows,
            )

        finally:

            conn.close()

        logger.info("Collector finalizado com sucesso.")

    except Exception as error:

        logger.exception(
            "Erro durante execução: %s",
            error,
        )

        sys.exit(1)


if __name__ == "__main__":
    main()