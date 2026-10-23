"""ws.console: the one place that writes to the terminal."""
import io
import logging

from ws import console


class Terminal(io.StringIO):
    def isatty(self):
        return True


def describe_table():
    def it_aligns_columns_two_spaces_apart_and_leaves_the_last_unpadded():
        assert console.table([('NAME', 'KIND'), ('robots-sim', 'autoproj'), ('r', 'x')]) == [
            'NAME        KIND', 'robots-sim  autoproj', 'r           x']

    def it_pads_a_column_before_an_empty_last_one_like_column_t():
        assert console.table([('a', ''), ('bbb', 'yes')]) == ['a    ', 'bbb  yes']


def describe_logging():
    def it_names_the_command_before_a_warning_or_an_error():
        stream = io.StringIO()
        console.setup('bootstrap', stream=stream)
        logging.getLogger('ws.settings').warning('added %s', 'a key')
        logging.getLogger('ws.settings').info('done')
        assert stream.getvalue() == 'ws bootstrap: added a key\ndone\n'

    def it_colours_warnings_yellow_and_errors_red_on_a_terminal():
        stream = Terminal()
        console.setup('x', stream=stream)
        logging.getLogger('ws.a').warning('w')
        logging.getLogger('ws.a').error('e')
        assert stream.getvalue() == '\033[33mws x: w\033[0m\n\033[31mws x: e\033[0m\n'

    def it_writes_plain_text_with_no_color_set():
        stream = Terminal()
        console.setup('x', stream=stream, environ={'NO_COLOR': '1'})
        logging.getLogger('ws.a').warning('w')
        assert stream.getvalue() == 'ws x: w\n'

    def it_shows_errors_only_when_quiet_and_debug_when_verbose():
        quiet, verbose = io.StringIO(), io.StringIO()
        console.setup('x', -1, stream=quiet)
        logging.getLogger('ws.a').warning('hidden')
        console.setup('x', 1, stream=verbose)
        logging.getLogger('ws.a').debug('shown')
        assert quiet.getvalue() == '' and verbose.getvalue() == 'shown\n'
