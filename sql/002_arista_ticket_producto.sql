-- Agrega la arista ticket -> producto (idempotente).
-- Aplicar desde deli-grafo-sistema-etl con cli.aplicar_sql.
-- Desde ese momento el cargador de cierre la crea al guardar el producto.
IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_mundo_Relacion_Tipo')
    ALTER TABLE mundo.Relacion DROP CONSTRAINT CK_mundo_Relacion_Tipo;
GO
ALTER TABLE mundo.Relacion ADD CONSTRAINT CK_mundo_Relacion_Tipo CHECK (Tipo IN (
    'work_item_objeto','work_item_patron','work_item_work_item','work_item_conocimiento',
    'work_item_ticket','accion_accion','pantalla_conocimiento','error_accion','patron_patron',
    'objeto_sql','trigger_tabla','pantalla_tabla','conocimiento_accion','conocimiento_objeto',
    'patron_conocimiento','patron_objeto','ticket_entorno','ticket_patron',
    'ticket_conocimiento','ticket_objeto','ticket_ticket','ticket_version','ticket_producto'));
GO
IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'CK_grafo_Arista_Tipo')
    ALTER TABLE grafo.Arista DROP CONSTRAINT CK_grafo_Arista_Tipo;
GO
ALTER TABLE grafo.Arista ADD CONSTRAINT CK_grafo_Arista_Tipo CHECK (Tipo IN (
    'work_item_objeto','work_item_patron','work_item_work_item','work_item_conocimiento',
    'work_item_ticket','accion_accion','pantalla_conocimiento','error_accion','patron_patron',
    'objeto_sql','trigger_tabla','pantalla_tabla','conocimiento_accion','conocimiento_objeto',
    'patron_conocimiento','patron_objeto','ticket_entorno','ticket_patron',
    'ticket_conocimiento','ticket_objeto','ticket_ticket','ticket_version','ticket_producto'));
GO
INSERT INTO grafo.AristaTipoValido (Tipo, OrigenTipo, DestinoTipo)
SELECT 'ticket_producto', 'ticket', 'producto'
WHERE NOT EXISTS (SELECT 1 FROM grafo.AristaTipoValido WHERE Tipo = 'ticket_producto');
GO
