# Archivos redistribuibles para instalador de Windows

## 1. PostgreSQL 16
Antes de ejecutar `empaquetado\construir_instalador.ps1`, coloque en esta carpeta el instalador oficial de PostgreSQL 16 para Windows x86-64 provisto por EnterpriseDB con el nombre exacto:

```text
empaquetado/redist/postgresql-16-windows-x64.exe
```

- **Licencia**: PostgreSQL License (gratuita y permisiva, apta para distribución comercial).
- **Ejecución**: El script de Inno Setup (`empaquetado/instalador.iss`) invoca este instalador en modo desatendido (`--mode unattended --unattendedmodeui minimal`) si detecta que la PC no tiene una instancia activa del servicio PostgreSQL local.

---

## 2. Driver USB para Impresora Térmica (Opcional para instalación desatendida)
Para que el instalador configure el driver WinUSB de forma 100% silenciosa:
- Coloque `wdi-simple.exe` (herramienta CLI de `libwdi`) en:
  ```text
  empaquetado/redist/wdi-simple.exe
  ```
- O alternativamente `zadig.exe` en:
  ```text
  empaquetado/redist/zadig.exe
  ```

Si se incluyen, `empaquetado/instalador.iss` los empaqueta automáticamente e invoca la instalación desatendida del driver WinUSB para el dispositivo SPRT Printer (`VID 0x0483`, `PID 0x5720`).
Los binarios `.exe` están excluidos en `.gitignore` para no subir binarios pesados al repositorio.
