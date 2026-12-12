{
    'name': 'OQA Logic Lab',
    'version': '19.0.1.0.0',
    'category': 'Hidden/Tools',
    'summary': 'Fake module with known show/hide, readonly, required, domain and onchange rules '
               'to check what oqa infers from a real Odoo.',
    'description': """
A test fixture, not a business module. Every rule has an id (R01..R20) in
LOGIC_MATRIX.md with the expected answer, so the output of `oqa form plan`
and of an oqa run can be compared with a known truth.
""",
    'depends': ['base'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'views/order_views.xml',
        'views/basic_views.xml',
        'views/dispatch_views.xml',
        'views/menus.xml',
        'data/lab_data.xml',
        'data/oqa.lab.dispatch.option.csv',
        'data/oqa.lab.dispatch.csv',
    ],
    'installable': True,
    'application': True,
    'author': 'oqa',
    'license': 'LGPL-3',
}
