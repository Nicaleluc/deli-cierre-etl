-- Ejemplo de catalogo (ver config/catalogo.template.json).
-- Categorias, subcategorias y sus combinaciones. Agrega solo lo que falta: no renombra
-- ni borra nada. Idempotente.
-- Se aplica desde deli-grafo-sistema-etl con cli.aplicar_sql.
SET XACT_ABORT ON;
BEGIN TRANSACTION;

DECLARE @nuevas TABLE (Categoria nvarchar(255), Sub nvarchar(255), Descripcion nvarchar(max));
INSERT INTO @nuevas (Categoria, Sub, Descripcion) VALUES
    (N'Comprobantes / Facturación', N'Emisión de facturas', N'error o falla al emitir o imprimir una factura'),
    (N'Comprobantes / Facturación', N'Anulación y notas de crédito o débito', N'anular o corregir comprobantes'),
    (N'Caja y tesorería', N'Caja y diferencias', N'faltantes, sobrantes, movimientos de caja'),
    (N'Caja y tesorería', N'Cheques', N'cartera, rechazados, talonarios'),
    (N'Caja y tesorería', N'Vales', N'vales de clientes'),
    (N'Artículo / Stock / Inventario', N'Alta y modificación de artículos', N'crear, habilitar o borrar artículos'),
    (N'Artículo / Stock / Inventario', N'Precios', N'listas y cambios de precio'),
    (N'Artículo / Stock / Inventario', N'Stock y movimientos', N'existencias, ingresos, egresos, transferencias'),
    (N'Usuarios / Acceso', N'Contraseñas y bloqueos', N'no puede entrar, clave'),
    (N'Usuarios / Acceso', N'Altas y permisos', N'crear usuarios, roles, permisos'),
    (N'Sistema', N'Instalación y actualización', N'instalar o actualizar programas'),
    (N'Sistema', N'Error del programa', N'cierres inesperados u otros errores');

INSERT INTO catalogo.Categoria (Id, Nombre)
SELECT (SELECT MAX(Id) FROM catalogo.Categoria) + ROW_NUMBER() OVER (ORDER BY n.Categoria), n.Categoria
FROM (SELECT DISTINCT Categoria FROM @nuevas) n
WHERE NOT EXISTS (SELECT 1 FROM catalogo.Categoria c
                  WHERE c.Nombre = n.Categoria COLLATE DATABASE_DEFAULT);

INSERT INTO catalogo.Subcategoria (Id, Nombre, Descripcion)
SELECT (SELECT MAX(Id) FROM catalogo.Subcategoria) + ROW_NUMBER() OVER (ORDER BY n.Sub), n.Sub, n.Descripcion
FROM @nuevas n
WHERE NOT EXISTS (SELECT 1 FROM catalogo.Subcategoria s
                  WHERE s.Nombre = n.Sub COLLATE DATABASE_DEFAULT);

INSERT INTO catalogo.Categoria_Subcategoria (CategoriaId, SubcategoriaId)
SELECT c.Id, s.Id
FROM @nuevas n
JOIN catalogo.Categoria c ON c.Nombre = n.Categoria COLLATE DATABASE_DEFAULT
CROSS APPLY (SELECT MIN(Id) AS Id FROM catalogo.Subcategoria
             WHERE Nombre = n.Sub COLLATE DATABASE_DEFAULT) s
WHERE NOT EXISTS (SELECT 1 FROM catalogo.Categoria_Subcategoria x
                  WHERE x.CategoriaId = c.Id AND x.SubcategoriaId = s.Id);

COMMIT;
