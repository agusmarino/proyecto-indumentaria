# Instalador redistribuible de PostgreSQL para Windows

Antes de ejecutar `empaquetado\construir_instalador.ps1`, coloque en esta carpeta el instalador oficial de PostgreSQL 16 para Windows x86-64 provisto por EnterpriseDB con el nombre exacto:

```text
empaquetado/redist/postgresql-16-windows-x64.exe
```

## Notas

- **Licencia**: PostgreSQL License (gratuita y permisiva, apta para distribución comercial).
- **Ejecución**: El script de Inno Setup (`empaquetado/instalador.iss`) invoca este instalador en modo desatendido (`--mode unattended --unattendedmodeui minimal`) si detecta que la PC no tiene una instancia activa del servicio PostgreSQL local.
- **Exclusión de Git**: Los ejecutables `.exe` están excluidos en `.gitignore` para no subir binarios pesados al repositorio.
