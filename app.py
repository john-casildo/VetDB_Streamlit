import streamlit as st
import requests
from requests.exceptions import RequestException
from typing import Any, Tuple, Optional

try:
	import pandas as pd
except Exception:
	pd = None

# Page configuration for Streamlit
# Must be called before any other Streamlit commands that affect layout or the UI.
st.set_page_config(
	page_title="Veterinary Clinic — Dashboard",
	page_icon="🐾",
	layout="wide",
	initial_sidebar_state="expanded",
)

# Config
API_BASE = st.secrets.get("API_BASE", "http://localhost:8000")


@st.cache_data(ttl=15)
def api_get(path: str, params: Optional[dict] = None, timeout: int = 5) -> Tuple[bool, Any, int, str]:
	"""Realiza una petición GET al API y maneja errores comunes.

	Returns: (ok, data_or_none, status_code, message)
	"""
	url = API_BASE.rstrip("/") + "/" + path.lstrip("/")
	try:
		resp = requests.get(url, params=params, timeout=timeout)
	except RequestException as e:
		# include attempted URL in message for debugging
		return False, None, 0, f"Connection error to {url}: {e}"

	status = resp.status_code
	if status == 200:
		try:
			return True, resp.json(), status, "OK"
		except Exception:
			# Return some of the response text to help debugging (truncated)
			text = resp.text or ""
			snippet = text[:1000] + ("..." if len(text) > 1000 else "")
			return False, None, status, f"Invalid JSON response from {url}: {snippet}"
	elif status == 404:
		return False, None, status, "Resource not found (404)"
	elif status == 501:
		# Endpoint exists but requires migration -> graceful handling
		return False, None, status, "Resource not available: requires migration (501)"
	else:
		# try to return JSON message if present
		try:
			data = resp.json()
			return False, data, status, data.get("detail", str(data))
		except Exception:
			# include response text for troubleshooting
			text = resp.text or ""
			snippet = text[:1000] + ("..." if len(text) > 1000 else "")
			return False, None, status, f"HTTP {status} from {url}: {snippet}"


def show_table_from_list(data: list):
	if pd is not None:
		try:
			df = pd.DataFrame(data)
			st.dataframe(df)
			return
		except Exception:
			pass
	# fallback simple table
	if not data:
		st.write("No hay datos para mostrar.")
		return
	# use st.table with list of dicts
	st.table(data)


def page_veterinarians():
	st.header("Veterinarians")
	ok, data, status, msg = api_get("veterinarians")
	if not ok:
		st.warning(f"No se pudo obtener /veterinarians ({status}): {msg}")
		return
	show_table_from_list(data)
	for v in data:
		with st.expander(f"{v.get('first_name', '')} {v.get('last_name', '')}"):
			st.json(v)


def page_owners():
	st.header("Owners")
	ok, data, status, msg = api_get("owners")
	if not ok:
		st.warning(f"No se pudo obtener /owners ({status}): {msg}")
		return
	show_table_from_list(data)
	for o in data:
		title = f"{o.get('first_name','')} {o.get('last_name','')}"
		with st.expander(title):
			st.json(o)
		# try to fetch pets per owner
		if 'owner_id' in o:
			ok2, pets, s2, m2 = api_get(f"owners/{o['owner_id']}/pets")
			if ok2:
				st.markdown("**Pets:**")
				show_table_from_list(pets)
			else:
				if s2 == 501:
					st.info("Información de mascotas no disponible (requiere migración)")


def page_pets():
	st.header("Pets")
	ok, data, status, msg = api_get("pets")
	if not ok:
		st.warning(f"No se pudo obtener /pets ({status}): {msg}")
		return
	show_table_from_list(data)
	for p in data:
		with st.expander(f"{p.get('name','')} ({p.get('species','')})"):
			st.json(p)
			pid = p.get('pet_id')
			if pid is not None:
				ok2, med, s2, m2 = api_get(f"pets/{pid}/medical-history")
				if ok2:
					st.markdown("**Medical history**")
					st.json(med)
				else:
					if s2 == 501:
						st.info("Medical history not available (requires migration)")



def page_appointments():
	st.header("Appointments")
	ok, data, status, msg = api_get("appointments")
	if not ok:
		st.warning(f"No se pudo obtener /appointments ({status}): {msg}")
		return
	show_table_from_list(data)
	for a in data:
		with st.expander(f"Appointment {a.get('appointment_id','')} - {a.get('status')}"):
			st.json(a)


def page_home():
	"""Página principal: métricas resumidas y lista pequeña de veterinarios populares."""
	st.header("Home — Resumen")

	# Fetch veterinarians and appointments (for fallback aggregation)
	ok_v, vets, sv, mv = api_get("veterinarians")
	ok_a, appts, sa, ma = api_get("appointments")
	# also fetch pets so we can determine the most-visited pet
	ok_p, pets, sp, mp = api_get("pets")

	# Basic overview metrics
	total_vets = len(vets) if ok_v and isinstance(vets, list) else 0
	# Determine the most-visited pet (prefer pets.visit_count if present, else derive from appointments)
	most_visited_name = None
	most_visited_count = 0
	# prefer explicit visit_count on pets
	if ok_p and isinstance(pets, list) and any('visit_count' in p for p in pets):
		counts = {p.get('pet_id'): int(p.get('visit_count') or 0) for p in pets}
		if counts:
			pid, cnt = max(counts.items(), key=lambda x: x[1])
			most_visited_count = cnt
			pet = next((p for p in pets if p.get('pet_id') == pid), None)
			if pet:
				most_visited_name = f"{pet.get('name','')} ({pet.get('species','')})"
	# fallback: aggregate from appointments
	if most_visited_name is None and ok_a and isinstance(appts, list):
		from collections import defaultdict
		pc = defaultdict(int)
		for a in appts:
			if a.get('status') == 'completed' and a.get('pet_id') is not None:
				pc[a['pet_id']] += 1
		if pc:
			pid, cnt = max(pc.items(), key=lambda x: x[1])
			most_visited_count = cnt
			# try to resolve pet name from pets list
			pet = None
			if ok_p and isinstance(pets, list):
				pet = next((p for p in pets if p.get('pet_id') == pid), None)
			if pet:
				most_visited_name = f"{pet.get('name','')} ({pet.get('species','')})"
			else:
				most_visited_name = f"Pet ID {pid}"
	# final fallback
	if most_visited_name is None:
		most_visited_name = "N/A"

	# compute total completed appointments (from appointments) as a useful overall metric
	total_completed = 0
	if ok_a and isinstance(appts, list):
		for ap in appts:
			if ap.get('status') == 'completed':
				total_completed += 1

	# Top-level summary in columns
	# also compute the most frequent visit type (reason) from appointments
	most_common_reason = "N/A"
	most_common_reason_count = 0
	if ok_a and isinstance(appts, list):
		from collections import Counter
		# collect non-empty reasons
		reasons = [ (a.get('reason') or '').strip() for a in appts if a.get('reason') ]
		if reasons:
			# normalize to lowercase for counting but keep an example original casing
			counter = Counter(r.lower() for r in reasons if r)
			if counter:
				reason_l, cnt = counter.most_common(1)[0]
				# try to find an example with original casing
				example = next((r for r in reasons if r.lower() == reason_l), reason_l)
				most_common_reason = example
				most_common_reason_count = cnt

	col1, col2, col3, col4 = st.columns(4)
	col1.metric("Total veterinarians", total_vets)
	# show most-visited pet and count
	col2.metric("Mascota más vista", f"{most_visited_name}")
	col3.metric("Citas completadas", total_completed)
	col4.metric("Tipo de visita más frecuente", f"{most_common_reason} ({most_common_reason_count})")
	

	st.markdown("---")
	st.subheader("Veterinarios más populares")

	# Determine popularity: prefer `total_appointments` if present, else aggregate from appointments
	top_list = []
	if ok_v and isinstance(vets, list) and any('total_appointments' in v for v in vets):
		# sort by total_appointments desc
		top_list = sorted(vets, key=lambda x: x.get('total_appointments') or 0, reverse=True)
	else:
		# aggregate appointments by veterinarian_id
		counts = {}
		if ok_a and isinstance(appts, list):
			for ap in appts:
				if ap.get('status') != 'completed':
					continue
				vid = ap.get('veterinarian_id')
				if vid is None:
					continue
				counts[vid] = counts.get(vid, 0) + 1

		# attach counts to vets
		if ok_v and isinstance(vets, list):
			for v in vets:
				v['_computed_appointments'] = counts.get(v.get('veterinarian_id'), 0)
			top_list = sorted(vets, key=lambda x: x.get('_computed_appointments', 0), reverse=True)

	# show a small list (top 5) with a compact layout
	if top_list:
		small = []
		for v in top_list[:5]:
			name = f"{v.get('first_name','')} {v.get('last_name','')}".strip()
			metric = v.get('total_appointments') if v.get('total_appointments') is not None else v.get('_computed_appointments', 0)
			small.append({"veterinarian": name, "appointments": metric})
		if pd is not None:
			df = pd.DataFrame(small)
			st.table(df)
		else:
			st.table(small)
	else:
		st.write("No hay datos de veterinarios para mostrar.")


def page_metrics():
	st.header("Metrics (veterinarians & pets)")
	st.write("Muestra las columnas de métricas añadidas por la migración (consultation_fee, total_appointments, last_visit_date, visit_count). Si la API no las expone, se intentarán calcular desde /appointments.")

	ok_v, vets, sv, mv = api_get("veterinarians")
	ok_p, pets, sp, mp = api_get("pets")

	# Helper: try to parse ISO datetime strings
	from datetime import datetime
	def parse_dt(s):
		if s is None:
			return None
		if isinstance(s, (datetime,)):
			return s
		try:
			# common ISO formats
			return datetime.fromisoformat(s)
		except Exception:
			try:
				from dateutil.parser import parse as dparse
				return dparse(s)
			except Exception:
				return None

	# If API doesn't expose metric columns, attempt to compute them from appointments
	need_vet_aggregate = True
	if ok_v and vets:
		if any('consultation_fee' in v or 'total_appointments' in v or 'rating' in v for v in vets):
			need_vet_aggregate = False

	need_pet_aggregate = True
	if ok_p and pets:
		if any('last_visit_date' in p or 'visit_count' in p for p in pets):
			need_pet_aggregate = False

	appointments_data = []
	if (need_vet_aggregate or need_pet_aggregate):
		ok_a, appointments_data, sa, ma = api_get("appointments")
		if not ok_a:
			# if appointments endpoint requires migration or is unavailable, inform the user
			if sa == 501:
				st.info("No se pueden calcular métricas automáticamente: el endpoint /appointments requiere migración")
			else:
				st.warning(f"No se pudieron obtener /appointments ({sa}): {ma}")

	# Build veterinarian metrics
	if not ok_v:
		if sv == 501:
			st.info("Veterinarians endpoint not available or requires migration")
	else:
		try:
			if vets:
				# if API provided columns already, prefer them
				if not need_vet_aggregate:
					# omit rating column per UI change; show consultation_fee and total_appointments
					cols = [c for c in ("veterinarian_id", "first_name", "last_name", "consultation_fee", "total_appointments") if any(c in v for v in vets)]
					if cols and pd is not None:
						df = pd.DataFrame(vets)[cols]
						st.subheader("Veterinarians metrics")
						st.dataframe(df)
					else:
						st.subheader("Veterinarians")
						show_table_from_list(vets)
				else:
					# compute aggregates from appointments
					from collections import defaultdict
					vet_counts = defaultdict(int)
					for a in appointments_data or []:
						if a.get('status') == 'completed' and a.get('veterinarian_id') is not None:
							vet_counts[a['veterinarian_id']] += 1
					rows = []
					for v in vets:
						rows.append({
							'veterinarian_id': v.get('veterinarian_id'),
							'first_name': v.get('first_name'),
							'last_name': v.get('last_name'),
							'consultation_fee': v.get('consultation_fee', 0.00),
							'total_appointments': vet_counts.get(v.get('veterinarian_id'), 0),
						})
					if pd is not None:
						df = pd.DataFrame(rows)
						st.subheader("Veterinarians metrics (computed from /appointments)")
						st.dataframe(df)
					else:
						st.subheader("Veterinarians metrics (computed)")
						show_table_from_list(rows)
		except Exception:
			show_table_from_list(vets)

	# Build pet metrics
	if not ok_p:
		if sp == 501:
			st.info("Pets endpoint not available or requires migration")
	else:
		try:
			if pets:
				if not need_pet_aggregate:
					cols = [c for c in ("pet_id", "name", "species", "last_visit_date", "visit_count") if any(c in p for p in pets)]
					if cols and pd is not None:
						df = pd.DataFrame(pets)[cols]
						st.subheader("Pets metrics")
						st.dataframe(df)
					else:
						st.subheader("Pets")
						show_table_from_list(pets)
				else:
					# compute from appointments
					from collections import defaultdict
					pet_counts = defaultdict(int)
					pet_last = {}
					for a in appointments_data or []:
						if a.get('status') == 'completed' and a.get('pet_id') is not None:
							pid = a['pet_id']
							pet_counts[pid] += 1
							ad = parse_dt(a.get('appointment_date'))
							if ad is not None:
								if pid not in pet_last or ad > pet_last[pid]:
									pet_last[pid] = ad
					rows = []
					for p in pets:
						rows.append({
							'pet_id': p.get('pet_id'),
							'name': p.get('name'),
							'species': p.get('species'),
							'last_visit_date': (pet_last.get(p.get('pet_id')).date().isoformat() if pet_last.get(p.get('pet_id')) else None),
							'visit_count': pet_counts.get(p.get('pet_id'), 0),
						})
					if pd is not None:
						df = pd.DataFrame(rows)
						st.subheader("Pets metrics (computed from /appointments)")
						st.dataframe(df)
					else:
						st.subheader("Pets metrics (computed)")
						show_table_from_list(rows)
		except Exception:
			show_table_from_list(pets)


def page_invoices():
	"""Invoices page: fetch and display invoices and related info."""
	st.header("Invoices")

	# Primary attempt
	ok, data, status, msg = api_get("invoices")
	if not ok:
		# If primary failed, show debugging info and try common alternative paths
		if status == 501:
			st.info("Invoices endpoint not available (requires migration)")
		else:
			st.warning(f"No se pudo obtener /invoices ({status}): {msg}")
			st.markdown("**Rutas probadas**")
			st.write(f"- {API_BASE.rstrip('/')}/invoices -> {status}")

		# Try alternatives (common variations) to help locate the API
		alternative_paths = [
			"billing/invoices",
			"payments/invoices",
			"invoice",
			"invoices/list",
		]
		found = False
		for p in alternative_paths:
			ok2, data2, s2, m2 = api_get(p)
			st.write(f"- Tried: {API_BASE.rstrip('/')}/{p} -> {s2}: {m2}")
			if ok2:
				ok, data, status, msg = True, data2, s2, m2
				st.success(f"Endpoint encontrado en: /{p}")
				found = True
				break
		if not found:
			st.info("No se encontró un endpoint válido para facturas entre las rutas comunes. Revisa la configuración de `API_BASE` o el API en el servidor.")
			return

	# If we get here, data is available
	show_table_from_list(data)

	for inv in data:
		title = inv.get('invoice_id') or inv.get('id') or f"Invoice {inv.get('invoice_id','')}"
		with st.expander(title):
			st.json(inv)
			# Try to show related owner or appointment if present
			if 'owner_id' in inv:
				ok2, owner, s2, m2 = api_get(f"owners/{inv['owner_id']}")
				if ok2:
					st.markdown("**Owner:**")
					st.json(owner)

			if 'appointment_id' in inv:
				ok3, appo, s3, m3 = api_get(f"appointments/{inv['appointment_id']}")
				if ok3:
					st.markdown("**Appointment:**")
					st.json(appo)


def main():
	st.title("Veterinary Clinic — Dashboard (Streamlit)")
	st.sidebar.title("Navegación")
	page = st.sidebar.radio("Seleccionar recurso", ["Home", "Veterinarians", "Owners", "Pets", "Appointments", "Metrics (veterinarians & pets)", "Invoices", "Settings"])

	if page == "Home":
		page_home()
	elif page == "Veterinarians":
		page_veterinarians()
	elif page == "Owners":
		page_owners()
	elif page == "Pets":
		page_pets()
	elif page == "Appointments":
		page_appointments()
	# Metrics page was missing from the routing; call the handler when selected
	elif page == "Metrics (veterinarians & pets)":
		page_metrics()

	elif page == "Invoices":
		page_invoices()
	else:
		st.header("Settings")
		st.write("API base:")
		st.write(API_BASE)
		st.info("Si necesitas cambiar la URL del API, añade `secrets.toml` con `API_BASE` o modifica la variable en el archivo.")


if __name__ == "__main__":
	main()