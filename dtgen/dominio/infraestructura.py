"""Plan de infraestructura determinista: landing zone, cuentas/suscripciones/proyectos por ambiente,
workspaces de Terraform, red (VPC/VNet) con subredes por zona, servicios administrados, reglas de red,
conectividad, recuperación ante desastres y etiquetas.

Sin IA: todo sale de las decisiones del DT, de su clasificación, de las reglas y de
`conocimiento/infraestructura.yaml`. El mismo DT siempre produce el mismo plan.
"""
import hashlib
import ipaddress
import math
import re
import unicodedata

from .modelos import DisenoTecnico


class ErrorInfraestructura(ValueError):
    pass


def slug(texto: str, max_len: int = 20) -> str:
    """Nombre corto válido para recursos de nube: minúsculas, sin tildes, guiones."""
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    vacias = {"de", "del", "la", "las", "el", "los", "en", "y", "para", "portal", "sistema", "solicitud"}
    palabras = [p for p in re.findall(r"[a-z0-9]+", t) if p not in vacias] or ["app"]
    return "-".join(palabras)[:max_len].strip("-")


def _contiene(texto: str, senales: list[str]) -> bool:
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(_ascii(s))}(?![a-z0-9])", t) for s in senales)


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


# ---------- red ----------
def bloque_por_defecto(nombre: str, cfg_red: dict, n_ambientes: int) -> str:
    """Bloque de la solución dentro de la supernet, derivado del nombre (estable). Debe confirmarse en el IPAM."""
    supernet = ipaddress.ip_network(cfg_red.get("supernet", "10.64.0.0/12"))
    prefijo = cfg_red.get("prefijo_ambiente", 19) - math.ceil(math.log2(max(1, n_ambientes)))
    if prefijo < supernet.prefixlen:
        raise ErrorInfraestructura("La supernet es demasiado pequeña para los ambientes requeridos")
    candidatos = 2 ** (prefijo - supernet.prefixlen)
    indice = int(hashlib.sha256(slug(nombre, 60).encode()).hexdigest()[:8], 16) % candidatos
    return str(next(x for i, x in enumerate(supernet.subnets(new_prefix=prefijo)) if i == indice))


def validar_bloque(bloque: str, cfg_red: dict, n_ambientes: int) -> ipaddress.IPv4Network:
    try:
        red = ipaddress.ip_network(bloque, strict=True)
    except ValueError as e:
        raise ErrorInfraestructura(f"Bloque CIDR inválido: {e}") from None
    if red.version != 4 or not red.is_private:
        raise ErrorInfraestructura("El bloque debe ser IPv4 privado (RFC 1918)")
    necesario = cfg_red.get("prefijo_ambiente", 19) - math.ceil(math.log2(max(1, n_ambientes)))
    if red.prefixlen > necesario:
        raise ErrorInfraestructura(f"El bloque {bloque} es pequeño: {n_ambientes} ambientes de "
                                   f"/{cfg_red.get('prefijo_ambiente', 19)} necesitan al menos un /{necesario}")
    return red


def _subredes(red_amb: ipaddress.IPv4Network, niveles: list[tuple[str, int]], zonas: list[str]) -> list[dict]:
    """Asigna subredes por nivel y zona dentro del bloque del ambiente, sin solaparse (de mayor a menor)."""
    salida, puntero = [], int(red_amb.network_address)
    fin = int(red_amb.broadcast_address)
    for nivel, prefijo in sorted(niveles, key=lambda x: x[1]):
        tam = 2 ** (32 - prefijo)
        for zona in zonas:
            puntero = -(-puntero // tam) * tam  # alinear al tamaño de la subred
            if puntero + tam - 1 > fin:
                raise ErrorInfraestructura(f"No caben las subredes en {red_amb}: aumenta prefijo_ambiente")
            salida.append({"nivel": nivel, "zona": zona,
                           "cidr": str(ipaddress.ip_network(f"{ipaddress.ip_address(puntero)}/{prefijo}"))})
            puntero += tam
    orden = {"publica": 0, "aplicacion": 1, "datos": 2, "endpoints": 3}
    return sorted(salida, key=lambda s: (orden.get(s["nivel"], 9), s["zona"]))


def _zonas(formato: str, region: str, n: int) -> list[str]:
    return [formato.format(region=region, letra="abcdef"[i], numero=i + 1) for i in range(n)]


USOS = {"publica": "Balanceador y WAF (entrada desde internet)", "aplicacion": "Cómputo: nodos y pods / instancias",
        "datos": "Base de datos, caché y mensajería (sin ruta a internet)",
        "endpoints": "Endpoints privados a servicios administrados"}


# ---------- plan ----------
def planificar(dt: DisenoTecnico, cfg: dict, parametros: dict | None = None) -> dict:
    """Plan completo de infraestructura. `parametros` (bloque, region, region_dr) los fija el arquitecto."""
    if not cfg or not cfg.get("proveedores"):
        return {}
    dec = {d.clave: d.opcion for d in dt.decisiones}
    proveedor = dec.get("proveedor_nube") or next(iter(cfg["proveedores"]))
    p = cfg["proveedores"].get(proveedor)
    if not p:
        raise ErrorInfraestructura(f"Proveedor sin configurar en infraestructura.yaml: {proveedor}")
    org, red_cfg = cfg.get("organizacion", {}), cfg.get("red", {})
    ctx, v = dt.contexto, dt.reglas.valor
    parametros = dict(parametros or {})
    solucion = slug(dt.nombre)
    prefijo_org = org.get("prefijo", "corp")
    ambientes = list(v("ambientes", None) or ["dev", "prod"])
    region = parametros.get("region") or p.get("region", "")
    critica = ctx.criticidad == "alta"
    region_dr = (parametros.get("region_dr") or p.get("region_dr")) if critica else None

    bloque = parametros.get("bloque") or bloque_por_defecto(dt.nombre, red_cfg, len(ambientes))
    red_sol = validar_bloque(bloque, red_cfg, len(ambientes))
    bloques_amb = list(red_sol.subnets(new_prefix=red_cfg.get("prefijo_ambiente", 19)))
    zonas_prod = red_cfg.get("zonas_produccion", {}).get(ctx.criticidad, 2)
    como_prod = set(red_cfg.get("ambientes_como_produccion", []))
    tam = red_cfg.get("subredes", {"aplicacion": 22, "publica": 24, "datos": 24, "endpoints": 26})
    niveles = [(n, tam[n]) for n in ("aplicacion", "publica", "datos", "endpoints")
               if n in tam and not (n == "publica" and ctx.exposicion != "internet")
               and not (n == "endpoints" and proveedor == "on_premise")]
    servicios = _servicios(dt, p, dec, cfg)
    computo = next((s for s in servicios if s["clave"] in ("kubernetes", "paas", "funciones")), None)
    lz = p.get("landing_zone", {})

    plan_ambientes = []
    for i, amb in enumerate(ambientes):
        es_prod = amb == "prod" or amb in como_prod
        n_zonas = zonas_prod if es_prod else 1
        zonas = _zonas(p.get("zona", "{region}-{numero}"), region, n_zonas)
        workspace = f"{solucion}-{amb}"
        plan_ambientes.append({
            "nombre": amb, "produccion": amb == "prod",
            "unidad": lz.get("nombre_unidad", "{prefijo}-{solucion}-{ambiente}").format(
                prefijo=prefijo_org, solucion=solucion, ambiente=amb),
            "agrupacion": lz.get("agrupacion_prod" if amb == "prod" else "agrupacion_no_prod", ""),
            "workspace": workspace, "estado": f"{solucion}/{amb}/terraform.tfstate",
            "region": region, "zonas": zonas, "cidr": str(bloques_amb[i]),
            "subredes": [{**s, "uso": USOS.get(s["nivel"], "")} for s in _subredes(bloques_amb[i], niveles, zonas)],
            "dimensionamiento": _dimension(ctx, es_prod, n_zonas, computo, dec),
        })

    clasificacion = "confidencial" if (ctx.contiene_pii or ctx.datos_financieros) else "interna"
    return {
        "proveedor": proveedor, "proveedor_nombre": p.get("nombre", proveedor),
        "red_nombre": p.get("red", "Red"), "firewall": p.get("firewall", ""),
        "parametros": {"bloque": str(red_sol), "region": region, "region_dr": region_dr},
        "parametros_fijados": {k: v for k, v in parametros.items() if v},  # los que fijó el arquitecto
        "bloque_confirmado": bool(parametros.get("bloque")),
        "landing_zone": {"herramienta": lz.get("herramienta", ""), "unidad": lz.get("unidad", ""),
                         "agrupacion": lz.get("agrupacion", "")},
        "ambientes": plan_ambientes,
        "servicios": servicios,
        "flujos": _flujos(dt, servicios, p, cfg, proveedor),
        "conectividad": _conectividad(dt, p, cfg),
        "recuperacion": _recuperacion(dt, p, region, region_dr),
        "etiquetas": {"solucion": solucion, "ambiente": "<ambiente>", "criticidad": ctx.criticidad,
                      "clasificacion_datos": clasificacion, "propietario": org.get("propietario", "Por definir"),
                      "centro_costo": org.get("centro_costo", "Por definir"), "gestionado_por": "terraform"},
        "iac": {"herramienta": "Terraform", "solucion": solucion, "prefijo": prefijo_org,
                "backend": p.get("iac", {}).get("backend", ""),
                "estructura": ["modules/red", "modules/computo", "modules/datos", "modules/seguridad",
                               "modules/observabilidad", *[f"envs/{a}" for a in ambientes]]},
    }


def _servicios(dt: DisenoTecnico, p: dict, dec: dict, cfg: dict) -> list[dict]:
    s = p.get("servicios", {})
    ctx = dt.contexto
    filas: list[dict] = []

    def agregar(clave: str, capacidad: str, motivo: str):
        if s.get(clave):
            filas.append({"clave": clave, "capacidad": capacidad, "servicio": s[clave], "motivo": motivo})

    computo = {"microservicios": "kubernetes", "monolito_modular": "paas", "serverless": "funciones"}
    patron = dec.get("patron_arquitectura", "monolito_modular")
    agregar(computo.get(patron, "paas"), "Cómputo", f"Decisión de arquitectura: {patron.replace('_', ' ')}")
    bd = {"relacional_postgresql": "postgresql", "documental_mongodb": "mongodb"}.get(dec.get("base_datos", ""), "")
    if bd:
        agregar(bd, "Base de datos", f"Decisión: {dec['base_datos'].replace('_', ' ')} · {p.get('alta_disponibilidad_bd', '')}")
    if dec.get("estilo_integracion") in ("eventos_asincronos", "hibrido"):
        agregar("mensajeria", "Mensajería", f"Integración {dec['estilo_integracion'].replace('_', ' ')}")
    if any("cach" in i.valor.lower() for i in dt.reglas.listas.get("plataforma", [])):
        agregar("cache", "Caché distribuida", "Regla de alta concurrencia")
    if ctx.exposicion == "internet":
        agregar("waf", "WAF y CDN", "Expuesto a internet")
        agregar("api_gateway", "API Gateway", "Único punto de entrada público")
    agregar("balanceador", "Balanceo de carga", "Entrada a la capa de aplicación")
    auth = dec.get("autenticacion", "")
    if auth in ("ciam_clientes", "mixto_ciam_y_corporativo"):
        agregar("identidad_clientes", "Identidad de clientes (CIAM)", f"Decisión: {auth.replace('_', ' ')}")
    if auth in ("oidc_corporativo", "mixto_ciam_y_corporativo"):
        agregar("identidad_corporativa", "Identidad corporativa (SSO)", f"Decisión: {auth.replace('_', ' ')}")
    texto_reqs = " ".join(r.descripcion for r in dt.requerimientos) + " " + " ".join(dt.alcance.entidades)
    if _contiene(texto_reqs, cfg.get("objetos", [])):
        agregar("objetos", "Almacenamiento de objetos", "Los requerimientos manejan archivos o documentos")
    agregar("secretos", "Secretos y llaves", "Regla base: secretos fuera del código, cifrado con llaves gestionadas")
    if patron != "serverless":
        agregar("registro", "Registro de imágenes", "Imágenes de contenedor firmadas y escaneadas")
    agregar("dns", "DNS", "Resolución pública y privada")
    agregar("logs", "Logs", "Regla base de observabilidad")
    agregar("metricas", "Métricas", "Regla base de observabilidad")
    agregar("trazas", "Trazas distribuidas", "Regla base de observabilidad")
    agregar("backup", "Respaldo", f"RPO {dt.reglas.valor('rpo', '—')}")
    if dt.alcance.integraciones and p.get("servicios", {}).get("nat"):
        agregar("nat", "Salida a internet", "Integraciones externas con lista de destinos permitidos")
    if any(_contiene(e, cfg.get("conectividad_privada", [])) for e in dt.alcance.integraciones):
        agregar("enlace_privado", "Enlace privado", "Integración con sistemas internos o legados")
    return filas


def _dimension(ctx, es_prod: bool, zonas: int, computo: dict | None, dec: dict) -> dict:
    """Punto de partida (validar con pruebas de carga): nodos/réplicas, base de datos y retención."""
    usuarios = max(1, ctx.usuarios_concurrentes)
    if es_prod:
        maximo = max(zonas * 2, -(-usuarios // 250))
        d = {"computo": f"mín. {zonas} (1 por zona), autoescalado hasta {maximo}",
             "base_datos": ("alta disponibilidad entre zonas" if zonas > 1 else "instancia única")
             + (" + réplica de lectura" if usuarios >= 1000 else ""),
             "respaldo": "35 días + copia en región DR" if ctx.criticidad == "alta" else "14 días"}
    else:
        d = {"computo": "mín. 1, autoescalado hasta 3", "base_datos": "instancia única (tamaño menor)",
             "respaldo": "7 días"}
    if computo and computo["clave"] == "funciones":
        d["computo"] = "bajo demanda (concurrencia reservada en producción)" if es_prod else "bajo demanda"
    return d


def _flujos(dt: DisenoTecnico, servicios: list[dict], p: dict, cfg: dict, proveedor: str) -> list[dict]:
    """Reglas de red mínimas (lista blanca): todo lo no listado se deniega."""
    claves = {s["clave"] for s in servicios}
    f = []
    if dt.contexto.exposicion == "internet":
        f.append({"origen": "Internet", "destino": "Subred pública (WAF / balanceador)", "puerto": "443/TCP",
                  "motivo": "Tráfico de usuarios con TLS 1.2+"})
        f.append({"origen": "Subred pública", "destino": "Subred de aplicación", "puerto": "443/TCP",
                  "motivo": "Del balanceador a la aplicación (TLS)"})
    else:
        f.append({"origen": "Red corporativa", "destino": "Subred de aplicación", "puerto": "443/TCP",
                  "motivo": "Usuarios internos (TLS)"})
    if "postgresql" in claves:
        f.append({"origen": "Subred de aplicación", "destino": "Subred de datos", "puerto": "5432/TCP",
                  "motivo": "PostgreSQL con TLS"})
    if "mongodb" in claves:
        f.append({"origen": "Subred de aplicación", "destino": "Subred de datos", "puerto": "27017/TCP",
                  "motivo": "MongoDB con TLS"})
    if "cache" in claves:
        f.append({"origen": "Subred de aplicación", "destino": "Subred de datos", "puerto": "6379/TCP",
                  "motivo": "Redis con TLS y autenticación"})
    if proveedor != "on_premise" and p.get("servicios", {}).get("endpoints"):
        f.append({"origen": "Subred de aplicación", "destino": "Endpoints privados", "puerto": "443/TCP",
                  "motivo": "Servicios administrados (secretos, colas, registro) sin salir a internet"})
    for e in dt.alcance.integraciones:
        privado = _contiene(e, cfg.get("conectividad_privada", []))
        f.append({"origen": "Subred de aplicación", "destino": f"{e} ({'enlace privado' if privado else 'salida NAT'})",
                  "puerto": "443/TCP (mTLS)" if privado else "443/TCP",
                  "motivo": "Integración por red privada" if privado else "Destino en lista blanca (FQDN)"})
    f.append({"origen": "Subred de datos", "destino": "Internet", "puerto": "—", "motivo": "DENEGADO: los datos no salen a internet"})
    f.append({"origen": "Cualquier otro", "destino": "Cualquier otro", "puerto": "—", "motivo": "DENEGADO por defecto"})
    return f


def _conectividad(dt: DisenoTecnico, p: dict, cfg: dict) -> list[dict]:
    s = p.get("servicios", {})
    salida = []
    for e in dt.alcance.integraciones:
        privado = _contiene(e, cfg.get("conectividad_privada", []))
        salida.append({"sistema": e,
                       "via": s.get("enlace_privado", "Enlace privado") if privado else
                       f"Internet vía {s.get('nat', 'NAT')} con lista blanca de destinos",
                       "seguridad": "mTLS + IP de origen fija" if privado else "TLS 1.2+, credenciales en secretos, reintentos con circuit breaker"})
    return salida


def _recuperacion(dt: DisenoTecnico, p: dict, region: str, region_dr: str | None) -> dict:
    rto, rpo = dt.reglas.valor("rto", "—"), dt.reglas.valor("rpo", "—")
    if not region_dr:
        return {"estrategia": "Respaldo y restauración en la misma región", "region_principal": region,
                "region_dr": "—", "rto": rto, "rpo": rpo,
                "detalle": "Respaldos automáticos con prueba de restauración"}
    rto_horas = _horas(str(rto))
    estrategia = ("Activo-pasivo en caliente (warm standby)" if rto_horas is not None and rto_horas <= 1
                  else "Piloto (pilot light)")
    return {"estrategia": estrategia, "region_principal": region, "region_dr": region_dr, "rto": rto, "rpo": rpo,
            "detalle": "Réplica de base de datos entre regiones, imágenes replicadas, infraestructura de DR "
                       "declarada en Terraform y simulacro de conmutación semestral"}


def _horas(texto: str) -> float | None:
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(min|h)", texto.lower())
    if not m:
        return None
    return float(m.group(1)) / (60 if m.group(2) == "min" else 1)


# ---------- vistas para exportar (las usan Markdown, Word, PowerPoint, ZIP y la UI) ----------
NIVELES = {"publica": "Pública", "aplicacion": "Aplicación", "datos": "Datos", "endpoints": "Endpoints privados"}


def tablas(plan: dict) -> dict[str, tuple[list[str], list[list[str]]]]:
    """Tablas listas para cualquier formato: {clave: (encabezados, filas)}."""
    if not plan.get("ambientes"):
        return {}
    lz = plan["landing_zone"]
    amb = plan["ambientes"]
    return {
        "landing_zone": ([ "Ambiente", lz.get("unidad") or "Unidad", lz.get("agrupacion") or "Agrupación",
                           "Workspace Terraform", "Red (CIDR)", "Zonas"],
                         [[a["nombre"], a["unidad"], a["agrupacion"], a["workspace"], a["cidr"], str(len(a["zonas"]))]
                          for a in amb]),
        "subredes": (["Ambiente", "Nivel", "Zona", "CIDR", "Uso"],
                     [[a["nombre"], NIVELES.get(s["nivel"], s["nivel"]), s["zona"], s["cidr"], s["uso"]]
                      for a in amb for s in a["subredes"]]),
        "subredes_por_nivel": (["Ambiente", "Nivel", "CIDR por zona"],
                               [[a["nombre"], NIVELES.get(n, n),
                                 " · ".join(s["cidr"] for s in a["subredes"] if s["nivel"] == n)]
                                for a in amb for n in dict.fromkeys(s["nivel"] for s in a["subredes"])]),
        "servicios": (["Capacidad", "Servicio", "Motivo"],
                      [[s["capacidad"], s["servicio"], s["motivo"]] for s in plan["servicios"]]),
        "dimensionamiento": (["Ambiente", "Cómputo", "Base de datos", "Respaldo"],
                             [[a["nombre"], a["dimensionamiento"]["computo"], a["dimensionamiento"]["base_datos"],
                               a["dimensionamiento"]["respaldo"]] for a in amb]),
        "flujos": (["Origen", "Destino", "Puerto", "Motivo"],
                   [[f["origen"], f["destino"], f["puerto"], f["motivo"]] for f in plan["flujos"]]),
        "conectividad": (["Sistema", "Vía", "Seguridad"],
                         [[c["sistema"], c["via"], c["seguridad"]] for c in plan["conectividad"]]),
    }


def resumen(plan: dict) -> list[tuple[str, str]]:
    """Pares (etiqueta, valor) con lo esencial del plan."""
    if not plan.get("ambientes"):
        return []
    p, r, lz = plan["parametros"], plan["recuperacion"], plan["landing_zone"]
    return [
        ("Proveedor", plan["proveedor_nombre"]),
        ("Landing zone", f"{lz['herramienta']} · una {lz['unidad'].lower()} por ambiente"),
        ("Región", p["region"] + (f" · DR en {p['region_dr']}" if p.get("region_dr") else "")),
        ("Bloque de red", p["bloque"] + ("" if plan.get("bloque_confirmado") else " (propuesto: confirmar en el IPAM)")),
        ("Red por ambiente", f"{plan['red_nombre']} /{_prefijo(plan['ambientes'][0]['cidr'])} · firewall: {plan['firewall']}"),
        ("Recuperación", f"{r['estrategia']} · RTO {r['rto']} / RPO {r['rpo']}"),
        ("IaC", f"{plan['iac']['herramienta']} · un workspace y un estado por ambiente"),
    ]


def _prefijo(cidr: str) -> str:
    return cidr.split("/")[1]


def archivos_iac(plan: dict) -> dict[str, str]:
    """Esqueleto de Terraform por ambiente (backend + variables). No contiene secretos."""
    from string import Template
    if not plan.get("ambientes"):
        return {}
    iac, salida = plan["iac"], {}
    for a in plan["ambientes"]:
        backend = Template(iac.get("backend", "")).safe_substitute(
            prefijo=iac["prefijo"], solucion=iac["solucion"], ambiente=a["nombre"], region=a["region"],
            workspace=a["workspace"])
        salida[f"envs/{a['nombre']}/backend.tf"] = backend
        subredes: dict[str, list[str]] = {}
        for s in a["subredes"]:
            subredes.setdefault(s["nivel"], []).append(s["cidr"])
        etiquetas = {**plan["etiquetas"], "ambiente": a["nombre"]}
        lineas = [
            f"# Generado por dtgen a partir del DT. Revisa antes de aplicar.",
            f'proveedor = "{plan["proveedor"]}"',
            f'solucion  = "{iac["solucion"]}"',
            f'ambiente  = "{a["nombre"]}"',
            f'unidad    = "{a["unidad"]}"   # {plan["landing_zone"]["unidad"]}',
            f'region    = "{a["region"]}"',
            "zonas     = [" + ", ".join(f'"{z}"' for z in a["zonas"]) + "]",
            f'cidr_red  = "{a["cidr"]}"',
            "",
            "subredes = {",
            *[f'  {n} = [' + ", ".join(f'"{c}"' for c in cs) + "]" for n, cs in subredes.items()],
            "}",
            "",
            "dimensionamiento = {",
            *[f'  {k} = "{v}"' for k, v in a["dimensionamiento"].items()],
            "}",
            "",
            "etiquetas = {",
            *[f'  {k} = "{v}"' for k, v in etiquetas.items()],
            "}",
        ]
        salida[f"envs/{a['nombre']}/terraform.tfvars"] = "\n".join(lineas) + "\n"
    salida["README.md"] = "\n".join([
        f"# Infraestructura como código · {iac['solucion']}", "",
        f"Proveedor: **{plan['proveedor_nombre']}**. Un workspace de Terraform y un estado remoto por ambiente.", "",
        "```", *iac["estructura"], "```", "",
        "| Ambiente | Workspace | Estado remoto | Red |", "|---|---|---|---|",
        *[f"| {a['nombre']} | `{a['workspace']}` | `{a['estado']}` | {a['cidr']} |" for a in plan["ambientes"]], "",
        "Uso:", "", "```bash", "cd envs/dev", "terraform init", "terraform plan -var-file=terraform.tfvars", "```", "",
        "Los módulos (`modules/*`) los aporta el equipo de plataforma. Este paquete define backend, red y variables.",
        "Las credenciales NO van aquí: se obtienen por identidad federada del pipeline (OIDC).", ""])
    return salida
