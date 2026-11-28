"""Чтение второй волны (`BankGatewayWave2`, apps/common/bank_wave2.py) для адаптеров банка А и банка в памяти.

Владелец подкаталога — dev-bank (Р-45). Подключает dev-agent: фабрика отдаёт эти классы вместо базовых,
а банк в памяти дополняется данными второй волны через `extend_memory_bank`. Методов подписи здесь нет.
"""

from apps.agent.gateway.wave2.bank_a import BankAGatewayWave2
from apps.agent.gateway.wave2.memory import MemoryGatewayWave2, Wave2Data, extend_memory_bank

__all__ = ["BankAGatewayWave2", "MemoryGatewayWave2", "Wave2Data", "extend_memory_bank"]
