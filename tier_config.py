"""Dados da oficina atual. O plano (basic, standard, premium) vem do JSON de cada oficina."""

from typing import Dict, Any, Optional

import oficina as tenants

def get_oficina_config(oficina_id: str) -> Optional[Dict[str, Any]]:
    """Retorna configuração de uma oficina específica."""
    o = tenants.obter(oficina_id)
    return o.dados if o else None

def get_campos_obrigatorios(oficina_id: str) -> list:
    """Retorna campos obrigatórios para uma oficina."""
    oficina = get_oficina_config(oficina_id)
    if not oficina:
        return ["nome", "telemovel", "assunto"]
    
    return oficina.get("regras_custom", {}).get("campos_obrigatorios", ["nome", "telemovel", "assunto"])

def get_servicos_oficina(oficina_id: str, servico_especifico: Optional[str] = None) -> Dict[str, Any]:
    """Retorna serviços disponíveis de uma oficina ou detalhes de um serviço específico."""
    oficina = get_oficina_config(oficina_id)
    if not oficina:
        return {}

    especialidades = oficina.get("especialidades", {})

    if servico_especifico:
        # Retorna a descrição detalhada de um serviço específico, se existir
        return {servico_especifico: especialidades.get(servico_especifico, "Serviço não encontrado.")}

    # Retorna apenas os 7 serviços principais
    return dict(list(especialidades.items())[:7])

def get_horario_oficina(oficina_id: str) -> Dict[str, str]:
    """Retorna horário de funcionamento de uma oficina."""
    oficina = get_oficina_config(oficina_id)
    if not oficina:
        return {}
    
    return oficina.get("horario", {})

def get_oficina_atual() -> str:
    """ID da oficina deste pedido (ver oficina.py)."""
    return tenants.atual().id
