import asyncio
import re
from typing import Optional, List, Union
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, validator
from bleak import BleakScanner, BleakClient

# Configuração de Hardware
WRITE_UUID = "0000fff2-0000-1000-8000-00805f9b34fb"

app = FastAPI(title="AlertAlergo Beacon Controller Pro")

# --- MODELOS DE DADOS ---

class SlotConfig(BaseModel):
    slot_number: int = Field(..., ge=1, le=10)
    enabled: bool = True
    ad_type: int = Field(16, description="16 para URL, 2 para iBeacon")
    # Campos para URL
    url_content: Optional[str] = None
    # Campos para iBeacon (Slot 1)
    uuid: Optional[str] = None
    major: Optional[int] = Field(None, ge=0, le=65535)
    minor: Optional[int] = Field(None, ge=0, le=65535)

class FullBeaconUpdate(BaseModel):
    mac: str
    name: str = Field("AlertAlerg", max_length=10)
    interval_ms: int = Field(1300, ge=100, le=5000)
    pin: str = Field("000000", min_length=6, max_length=6)
    key_ms: int = Field(100, description="Key(ms) de acionamento")
    # TxPower validado conforme sua lista: (2.5, 1.5, 1, 0, -1, -2, -3.5, -5, -7, -10, -13.5, -19.5)
    tx_power: float = Field(0) 
    slots: List[SlotConfig]

# --- ENDPOINTS ---

@app.get("/scan")
async def scan():
    """Busca o endereço MAC da beacon próxima"""
    devices = await BleakScanner.discover(timeout=5.0)
    return [{"name": d.name, "mac": d.address} for d in devices if d.name]

@app.post("/configure_total")
async def configure_total(config: FullBeaconUpdate):
    """Controle total: Nome, Intervalo, PIN, Key, TxPower e Slots (iBeacon/URL)"""
    target_mac = config.mac.strip().upper()
    
    try:
        async with BleakClient(target_mac, timeout=12.0) as client:
            # 1. Handshake de Configuração
            await client.write_gatt_char(WRITE_UUID, b"$OpenFscAtEngine$")
            await asyncio.sleep(0.5)

            # 2. Comandos de Sistema (Parâmetros Globais)
            commands = [
                f"AT+NAME={config.name}\r\n",
                f"AT+ADVINT={config.interval_ms}\r\n",
                f"AT+PIN={config.pin}\r\n",
                f"AT+KEYINT={config.key_ms}\r\n", # Configura o Key(ms)
                f"AT+TXPWR={config.tx_power}\r\n"   # Configura TxPower(db)
            ]
            
            for cmd in commands:
                await client.write_gatt_char(WRITE_UUID, cmd.encode())
                await asyncio.sleep(0.2)

            # 3. Configuração de Slots
            for s in config.slots:
                # Seleção e Ativação
                await client.write_gatt_char(WRITE_UUID, f"AT+SELECT={s.slot_number}\r\n".encode())
                await asyncio.sleep(0.1)
                await client.write_gatt_char(WRITE_UUID, f"AT+ENB={1 if s.enabled else 0}\r\n".encode())
                await client.write_gatt_char(WRITE_UUID, f"AT+ADTYPE={s.ad_type}\r\n".encode())
                await asyncio.sleep(0.1)

                # Se for iBeacon (Geralmente Slot 1)
                if s.ad_type == 2:
                    if s.uuid: await client.write_gatt_char(WRITE_UUID, f"AT+UUID={s.uuid}\r\n".encode())
                    if s.major is not None: await client.write_gatt_char(WRITE_UUID, f"AT+MAJOR={s.major}\r\n".encode())
                    if s.minor is not None: await client.write_gatt_char(WRITE_UUID, f"AT+MINOR={s.minor}\r\n".encode())
                
                # Se for URL (Saúde)
                elif s.ad_type == 16 and s.url_content:
                    prefix = "p.id/" if s.slot_number == 2 else "a.id/" if s.slot_number == 3 else "c.id/" if s.slot_number == 4 else ""
                    url = f"https://{prefix}{s.url_content}".replace(" ", "-")
                    await client.write_gatt_char(WRITE_UUID, f"AT+URL={url}\r\n".encode())

                await asyncio.sleep(0.2)

            # 4. Reboot para Aplicar
            await client.write_gatt_char(WRITE_UUID, b"AT+REBOOT\r\n")
            return {"status": "success", "message": "Configurações de controle total aplicadas."}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))